"""Script helper: finds Bangla that is written like a book and suggests how a person would say it.

Fixed rules and word lists. Nothing leaves the PC and nothing is changed here: the user accepts or skips each suggestion.
The rules do not understand meaning, so a rule that is wrong as often as right does not belong in this file.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from .normalizer import SHORT, nfc

Kind = Literal["old", "word", "long", "comma", "question", "stop"]
LONG = 18  # words. About 7 seconds of speech, more than a person says in one breath.


@dataclass(frozen=True)
class Suggestion:
    start: int
    end: int
    old: str
    new: str | None  # None: worth changing, but only the writer can say how
    kind: Kind
    words: int = 0  # length of the sentence, for "long"


# --- verbs -----------------------------------------------------------------------------------------------------------
def _forms(
    noun: str, part: str, here: str, inf: str, past: str = "", future: str = "", now: str = "", please: str = ""
) -> list[str]:
    """All forms of a modern verb in one fixed order, so that a form of one verb can be swapped for the same form of another.

    here: present for he, he (polite) and I. The rest are stems: করতে, করল, করবে, করছে.
    """
    he, sir, me = here.split()
    past, future = past or inf, future or inf
    now = now or inf + "ছ"
    please = please or inf + "ুন"
    of, at = (noun + "র", noun + "য়")
    return [
        noun, of, at, inf + "তে", part, past + "লে", he, sir, me,
        *(now + e for e in ("ে", "েন", "ি", "িল", "িলেন", "িলাম")),
        *(part + "ছ" + e for e in ("ে", "েন", "ি", "িল", "িলেন", "িলাম")),
        past + "ল", past + "লেন", past + "লাম", future + "বে", future + "বেন", future + "ব",
        inf + "ত", inf + "তেন", inf + "তাম", please, he + "নি", sir + "নি", me + "নি",
    ]  # fmt: skip


_PART, _HE = 4, 6  # "করে" is both "having done" and "he does"
_VERBS = {
    "করা": _forms("করা", "করে", "করে করেন করি", "কর"),
    "হওয়া": _forms("হওয়া", "হয়ে", "হয় হন হই", "হ", now="হচ্ছ", please="হোন"),
    "পাওয়া": _forms("পাওয়া", "পেয়ে", "পায় পান পাই", "পে", future="পা", now="পাচ্ছ", please="পান"),
    "দেওয়া": _forms("দেওয়া", "দিয়ে", "দেয় দেন দিই", "দি", future="দে", now="দিচ্ছ", please="দিন"),
    "নেওয়া": _forms("নেওয়া", "নিয়ে", "নেয় নেন নিই", "নি", future="নে", now="নিচ্ছ", please="নিন"),
    "যাওয়া": _forms("যাওয়া", "গিয়ে", "যায় যান যাই", "যে", past="গে", future="যা", now="যাচ্ছ", please="যান"),
    "খাওয়া": _forms("খাওয়া", "খেয়ে", "খায় খান খাই", "খে", future="খা", now="খাচ্ছ", please="খান"),
    "আসা": _forms("আসা", "এসে", "আসে আসেন আসি", "আস", past="এ"),
    "থাকা": _forms("থাকা", "থেকে", "থাকে থাকেন থাকি", "থাক"),
    "দেখা": _forms("দেখা", "দেখে", "দেখে দেখেন দেখি", "দেখ"),
    "বলা": _forms("বলা", "বলে", "বলে বলেন বলি", "বল"),
    "কেনা": _forms("কেনা", "কিনে", "কেনে কেনেন কিনি", "কিন"),
    "শোনা": _forms("শোনা", "শুনে", "শোনে শোনেন শুনি", "শুন"),
    "তোলা": _forms("তোলা", "তুলে", "তোলে তোলেন তুলি", "তুল"),
    "ওঠা": _forms("ওঠা", "উঠে", "ওঠে ওঠেন উঠি", "উঠ"),
    "বোঝা": _forms("বোঝা", "বুঝে", "বোঝে বোঝেন বুঝি", "বুঝ"),
    "ফেরা": _forms("ফেরা", "ফিরে", "ফেরে ফেরেন ফিরি", "ফির"),
    "ছাড়া": _forms("ছাড়া", "ছেড়ে", "ছাড়ে ছাড়েন ছাড়ি", "ছাড়"),
    "বাড়া": _forms("বাড়া", "বেড়ে", "বাড়ে বাড়েন বাড়ি", "বাড়"),
    "কমা": _forms("কমা", "কমে", "কমে কমেন কমি", "কম"),
    "নামা": _forms("নামা", "নেমে", "নামে নামেন নামি", "নাম"),
    "ঘটা": _forms("ঘটা", "ঘটে", "ঘটে ঘটেন ঘটি", "ঘট"),
    "পরা": _forms("পরা", "পরে", "পরে পরেন পরি", "পর"),
    "পারা": _forms("পারা", "পেরে", "পারে পারেন পারি", "পার"),
    **{
        s + "ানো": _forms(s + "ানো", s + "িয়ে", f"{s}ায় {s}ান {s}াই", s + "া", now=s + "াচ্ছ", please=s + "ান")
        for s in ("পাঠ", "জান", "বাড়", "কম")
    },
}
_VERBS["আসা"][21] = "এলো"
_VERBS["যাওয়া"][15:18] = ["গেছে", "গেছেন", "গেছি"]
_VERBS["হওয়া"][21] = "হলো"
_VERBS["হওয়া"][27] = "হতো"
# অবস্থান করছে is আছে, not থাকছে
_VERBS["থাকা/আছে"] = [
    *_VERBS["থাকা"][:9], "আছে", "আছেন", "আছি", "ছিল", "ছিলেন", "ছিলাম", *_VERBS["থাকা"][15:18], "ছিল", "ছিলেন", "ছিলাম", *_VERBS["থাকা"][21:]
]  # fmt: skip
_SAME = {"করলো": "করল", "করতো": "করত", "করবো": "করব", "হল": "হলো", "হত": "হতো", "হবো": "হব", "পেলো": "পেল", "পাবো": "পাব"}

# noun + helper verb -> what people say. "" keeps the helper verb and only changes the noun.
_PAIRS = """
প্রদান করা=দেওয়া  গ্রহণ করা=নেওয়া  ক্রয় করা=কেনা  লাভ করা=পাওয়া  গমন করা=যাওয়া  আগমন করা=আসা  প্রেরণ করা=পাঠানো
আহার করা=খাওয়া  ভক্ষণ করা=খাওয়া  ভোজন করা=খাওয়া  শ্রবণ করা=শোনা  অবলোকন করা=দেখা  বসবাস করা=থাকা  অবস্থান করা=থাকা/আছে
জ্ঞাপন করা=জানানো  অবহিত করা=জানানো  ব্যক্ত করা=জানানো  উল্লেখ করা=বলা  উত্তোলন করা=তোলা  ত্যাগ করা=ছাড়া  পরিধান করা=পরা
অবতরণ করা=নামা  আরোহণ করা=ওঠা  প্রত্যাবর্তন করা=ফেরা  প্রস্থান করা=চলে যাওয়া  উপলব্ধি করা=বোঝা  অনুধাবন করা=বোঝা
বৃদ্ধি পাওয়া=বাড়া  বৃদ্ধি করা=বাড়ানো  হ্রাস পাওয়া=কমা  হ্রাস করা=কমানো  সক্ষম হওয়া=পারা
জন্মগ্রহণ করা=জন্ম নেওয়া  অংশগ্রহণ করা=অংশ নেওয়া  মৃত্যুবরণ করা=মারা যাওয়া
নির্মাণ করা=তৈরি করা  প্রস্তুত করা=তৈরি করা  সম্পন্ন করা=শেষ করা  সম্পন্ন হওয়া=শেষ হওয়া  জিজ্ঞাসা করা=জিজ্ঞেস করা
অনুষ্ঠিত হওয়া=হওয়া  সংঘটিত হওয়া=ঘটা  পরিলক্ষিত হওয়া=দেখা যাওয়া  দৃষ্টিগোচর হওয়া=দেখা যাওয়া
"""


def _pairs() -> dict[tuple[str, str], tuple[str, str]]:
    """(noun, form of the helper) -> (spoken, spoken when it ends its clause)"""
    out = {}
    for left, right in (p.split("=") for p in re.split(r"\s{2,}|\n", nfc(_PAIRS)) if p.strip()):
        noun, helper = left.split()
        *before, verb = right.split()
        have, want = _VERBS_N[helper], _VERBS_N[verb]
        for i, form in enumerate(have):
            if i != _HE or have[_PART] != have[_HE]:
                last = want[_HE] if i == _PART and have[_PART] == have[_HE] else want[i]
                out[noun, form] = (" ".join([*before, want[i]]), " ".join([*before, last]))
        for other, usual in _SAME_N.items():
            if usual in have:
                out[noun, other] = out[noun, usual]
    return out


# --- the old written form (sadhu bhasha) -----------------------------------------------------------------------------
def _old_verbs() -> dict[str, str]:
    out: dict[str, str] = {}
    who = ("ে", "েন", "ি", "িল", "িলেন", "িলাম")

    def add(old: str, new: str, table: str) -> None:
        for pair in table.split():
            a, b = pair.split("=")
            out[old + a] = new + b

    # stem, how "-িবার" is said
    plain = """কর করার|বল বলার|দেখ দেখার|শুন শোনার|লিখ লেখার|চল চলার|ধর ধরার|পড় পড়ার|মার মারার|রাখ রাখার|থাক থাকার|জান জানার
    মান মানার|হাস হাসার|কাঁদ কাঁদার|ডাক ডাকার|উঠ ওঠার|বস বসার|খুঁজ খোঁজার|বুঝ বোঝার|ফির ফেরার|মিল মেলার|কাট কাটার|ছাড় ছাড়ার|আন আনার
    ঘুর ঘোরার|খেল খেলার|ভাব ভাবার|পার পারার|লাগ লাগার|নাম নামার|কাঁপ কাঁপার|হাঁট হাঁটার|ফেল ফেলার|তুল তোলার|খুল খোলার|ভুল ভোলার|কিন কেনার|মিশ মেশার|থাম থামার"""
    # "having done" of these changes its vowel: রাখিয়া, রেখে
    front = {"মার": "মের", "রাখ": "রেখ", "থাক": "থেক", "জান": "জেন", "মান": "মেন", "হাস": "হেস", "কাঁদ": "কেঁদ", "ডাক": "ডেক", "কাট": "কেট",
             "ছাড়": "ছেড়", "আন": "এন", "ভাব": "ভেব", "পার": "পের", "লাগ": "লেগ", "নাম": "নেম", "কাঁপ": "কেঁপ", "হাঁট": "হেঁট", "থাম": "থেম"}  # fmt: skip
    for s, use in (x.split() for x in re.split(r"[|\n]", plain)):
        done = front.get(s, s) + "ে"
        for e in who:
            out[f"{s}িয়াছ{e}"], out[f"{s}িতেছ{e}"] = f"{done}ছ{e}", f"{s}ছ{e}"
        out[s + "িয়া"], out[s + "িবার"] = done, use
        add(s, s, "িল=ল িলেন=লেন িলাম=লাম িবে=বে িবেন=বেন িব=ব িত=ত িতেন=তেন িতাম=তাম িতে=তে িলে=লে")
    for s in [
        "কর",
        "জান",
        "দেখ",
        "পাঠ",
        "দাঁড়",
        "চাল",
        "লাগ",
        "হার",
        "তাক",
        "বান",
        "বস",
        "ঘুম",
        "বেড়",
        "কাট",
        "নাম",
        "দৌড়",
        "পাল",
        "সাজ",
        "বাড়",
    ]:  # জানাইয়া, জানিয়ে
        for e in who:
            out[f"{s}াইয়াছ{e}"], out[f"{s}াইতেছ{e}"] = f"{s}িয়েছ{e}", f"{s}াচ্ছ{e}"
        add(s, s, "াইয়া=িয়ে াইবার=ানোর াইল=াল াইলেন=ালেন াইলাম=ালাম াইবে=াবে াইবেন=াবেন াইব=াব াইতে=াতে াইলে=ালে")
    for s, done, now in (("হই", "হয়ে", "হচ্ছ"), ("পাই", "পেয়ে", "পাচ্ছ"), ("খাই", "খেয়ে", "খাচ্ছ"), ("লই", "নিয়ে", "নিচ্ছ"),
                         ("দি", "দিয়ে", "দিচ্ছ"), ("নি", "নিয়ে", "নিচ্ছ"), ("গি", "গিয়ে", ""), ("যাই", "গিয়ে", "যাচ্ছ"),
                         ("আসি", "এসে", "আসছ"), ("চাহি", "চেয়ে", "চাইছ"), ("রহি", "রয়ে", ""), ("কহি", "বলে", "বলছ")):  # fmt: skip
        out[s + "য়া"] = done
        for e in who:
            out[f"{s}য়াছ{e}"] = f"{done}ছ{e}"
            if now:
                out[f"{s}তেছ{e}"] = f"{now}{e}"
    del out["রহিয়া"]
    add("হই", "হ", "ল=লো লেন=লেন লাম=লাম বে=বে বেন=বেন ব=ব ত=তো তেন=তেন লে=লে বার=ওয়ার")
    add("পাই", "প", "ল=েল লেন=েলেন লাম=েলাম বে=াবে বেন=াবেন ব=াব ত=েত তেন=েতেন তে=েতে লে=েলে বার=াওয়ার")
    add("খাই", "খ", "ল=েল লেন=েলেন লাম=েলাম বে=াবে বেন=াবেন ব=াব ত=েত তেন=েতেন তে=েতে লে=েলে বার=াওয়ার")
    add("লই", "ন", "ল=িল লেন=িলেন লাম=িলাম বে=েবে বেন=েবেন ব=েব ত=িত তে=িতে লে=িলে বার=েওয়ার")
    add("যাই", "", "বে=যাবে বেন=যাবেন ব=যাব ত=যেত তেন=যেতেন তে=যেতে লে=গেলে বার=যাওয়ার")
    add("আসি", "", "ল=এলো লেন=এলেন লাম=এলাম বে=আসবে বেন=আসবেন ব=আসব ত=আসত তেন=আসতেন তে=আসতে লে=এলে বার=আসার")
    add("চাহি", "চাই", "ল=ল লেন=লেন লাম=লাম বে=বে বেন=বেন তে=তে ত=ত তেন=তেন লে=লে")
    add("কহি", "বল", "ল=ল লেন=লেন লাম=লাম বে=বে বেন=বেন তে=তে ত=ত তেন=তেন লে=লে বার=ার")
    add("", "", "রহিল=রইল রহিলেন=রইলেন দিবার=দেওয়ার হউক=হোক হউন=হোন নহে=নয় নহেন=নন নহি=নই নহিলে=না_হলে")
    # these are ordinary modern words
    for w in ["লিখিত", "মিলিত", "চলিত", "ভাবিত", "হাসিল", "মানিত", "ফিরিত", "জানিত", "কাটিত", "পারিবার", "নামিবার"]:
        out.pop(w, None)
    return {k: v.replace("_", " ") for k, v in out.items()}


_OLD_WORDS = """
তাহা=তা তাহার=তার তাঁহার=তাঁর তাহারা=তারা তাঁহারা=তাঁরা তাহাদের=তাদের তাঁহাদের=তাঁদের তাহাকে=তাকে তাঁহাকে=তাঁকে তাহাদিগকে=তাদের তাহাতে=তাতে
তাহারই=তারই তাহাই=তা-ই তাহাও=তাও ইহা=এটা ইহার=এর ইহাতে=এতে ইহাকে=একে ইহাদের=এদের ইহারা=এরা ইহাই=এটাই ইহাও=এটাও উহা=ওটা উহার=ওর উহাকে=ওকে
উহারা=ওরা উহাদের=ওদের যাহা=যা যাহার=যার যাহারা=যারা যাহাদের=যাদের যাহাকে=যাকে যাহাতে=যাতে কাহার=কার কাহারও=কারও কাহাকে=কাকে কাহাকেও=কাউকে
কেহ=কেউ কেহই=কেউই সহিত=সঙ্গে তথাপি=তবু অদ্য=আজ গতকল্য=গতকাল আগামীকল্য=আগামীকাল রাত্রি=রাত রাত্রে=রাতে রাত্রিতে=রাতে রাত্রির=রাতের
কিয়ৎক্ষণ=কিছুক্ষণ যদ্যপি=যদিও নচেৎ=না_হলে নতুবা=না_হলে হস্ত=হাত হস্তে=হাতে গৃহ=ঘর গৃহে=ঘরে গৃহের=ঘরের
নূতন=নতুন কলিকাতা=কলকাতা কলিকাতার=কলকাতার কলিকাতায়=কলকাতায় চারি=চার যে-সকল=যেসব এক্ষণে=এখন এইরূপ=এমন সেইরূপ=তেমন যেরূপ=যেমন সেরূপ=তেমন কিরূপ=কেমন
"""

# --- bookish words ---------------------------------------------------------------------------------------------------
_BOOKISH = """
অত্যন্ত=খুব অতিশয়=খুব সর্বদা=সব_সময় সর্বাপেক্ষা=সবচেয়ে বৃহত্তম=সবচেয়ে_বড় ক্ষুদ্রতম=সবচেয়ে_ছোট বৃহৎ=বড় ক্ষুদ্র=ছোট
অধিক=বেশি অধিকাংশ=বেশির_ভাগ অধিকতর=আরও_বেশি প্রায়শই=প্রায়ই বর্তমানে=এখন পরবর্তীতে=পরে পরবর্তীকালে=পরে ইতিপূর্বে=এর_আগে ইতঃপূর্বে=এর_আগে
ইতোপূর্বে=এর_আগে পূর্বেই=আগেই সুতরাং=তাই অতএব=তাই অতঃপর=তারপর এমতাবস্থায়=এই_অবস্থায় উপরোক্ত=ওপরের উপর্যুক্ত=ওপরের নিম্নোক্ত=নিচের নিম্নলিখিত=নিচের
উক্ত=ওই বিধায়=বলে দ্বারা=দিয়ে অর্থাৎ=মানে যথা=যেমন ব্যতীত=ছাড়া ব্যতিরেকে=ছাড়া নিকট=কাছে নিকটে=কাছে সকল=সব সকলে=সবাই সকলেই=সবাই সকলের=সবার সকলকে=সবাইকে
পিতা=বাবা পিতার=বাবার পিতাকে=বাবাকে মাতার=মায়ের ভ্রাতা=ভাই ভগ্নি=বোন বৃক্ষ=গাছ বৃক্ষের=গাছের বৃক্ষে=গাছে পুষ্প=ফুল পুস্তক=বই পুস্তকের=বইয়ের গ্রন্থ=বই গ্রন্থের=বইয়ের
গ্রন্থে=বইয়ে মূল্য=দাম মূল্যের=দামের মূল্যে=দামে ক্রয়=কেনা বিক্রয়=বিক্রি বিক্রয়ের=বিক্রির বিলম্ব=দেরি বিলম্বে=দেরিতে শীঘ্রই=খুব_তাড়াতাড়ি তৎক্ষণাৎ=সঙ্গে_সঙ্গে
আরম্ভ=শুরু সমাপ্ত=শেষ প্রয়োজন=দরকার প্রয়োজনীয়=দরকারি প্রয়োজনে=দরকারে আবশ্যক=দরকার উত্তম=ভালো জনসাধারণ=সাধারণ_মানুষ জনসাধারণের=সাধারণ_মানুষের
চিকিৎসক=ডাক্তার চিকিৎসকের=ডাক্তারের চিকিৎসকেরা=ডাক্তাররা চিকিৎসকরা=ডাক্তাররা যানবাহন=গাড়ি যানবাহনের=গাড়ির ব্যয়=খরচ ব্যয়ের=খরচের সম্ভবত=হয়তো
কদাচিৎ=খুব_কম ক্রমশ=আস্তে_আস্তে ক্রমশই=আস্তে_আস্তে পুনরায়=আবার একত্রে=একসঙ্গে অন্যথায়=না_হলে কিঞ্চিৎ=একটু সদৃশ=মতো যদ্দ্বারা=যা_দিয়ে তদ্ব্যতীত=তা_ছাড়া
সম্মুখে=সামনে পশ্চাতে=পেছনে অভ্যন্তরে=ভেতরে এরূপ=এমন নিমিত্তে=জন্য নিমিত্ত=জন্য যাবতীয়=সব স্বীয়=নিজের প্রত্যহ=রোজ প্রতিনিয়ত=সব_সময় অবিলম্বে=এখনই
অচিরেই=খুব_তাড়াতাড়ি যৎসামান্য=সামান্য প্রাক্কালে=ঠিক_আগে প্রারম্ভে=শুরুতে পরিশেষে=শেষে সমগ্র=পুরো সমুদয়=সব ন্যূনতম=সবচেয়ে_কম
"""

# --- sentences -------------------------------------------------------------------------------------------------------
_JOIN = {
    "এবং": "আর",
    "আর": "আর",
    "কিন্তু": "কিন্তু",
    "তবে": "তবে",
    "তাই": "তাই",
    "কারণ": "কারণ",
    "ফলে": "ফলে",
    "অথচ": "অথচ",
    "সেজন্য": "সেজন্য",
    "সুতরাং": "তাই",
    "অতএব": "তাই",
}
_AFTER_COMMA = {"যা": "এটা", "যার": "এর", "যেখানে": "সেখানে"}
# The first half depends on the second: যখন …, তখন …
_NEEDS_MORE = (
    "যে যেসব যেসকল যখন যদি যদিও যেহেতু যারা যাঁরা যা যত যতই যতক্ষণ যতদিন যেখানে যেভাবে যার যাঁর যাদের যাকে যিনি যেদিন যেই যেন যেমন যাহা যাহার যাহারা"
)
_SAYS = ("বল", "জান", "লেখ", "লিখ", "কহ", "দাবি", "অভিযোগ", "মন্তব্য")  # বলেন, "…"
_OPENERS = (
    "যাই হোক", "যা হোক", "সত্যি বলতে কী", "সত্যি বলতে", "সত্যি কথা বলতে", "মজার ব্যাপার হলো", "মজার বিষয় হলো", "আচ্ছা", "হ্যাঁ", "প্রথমত", "দ্বিতীয়ত", "তৃতীয়ত",
    "অর্থাৎ", "এছাড়া", "তাছাড়া", "উদাহরণস্বরূপ", "সৌভাগ্যক্রমে", "দুর্ভাগ্যক্রমে", "সংক্ষেপে",
)  # fmt: skip
_ASKS = ("কেন", "কীভাবে", "কিভাবে", "কোথায়", "কোথা", "কখন", "কেমন", "কাকে")
_REPORTS = ("জান", "জেন", "বুঝ", "বোঝ", "দেখ", "বল", "শুন", "শোন", "ভাব", "প্রশ্ন", "বিষয়", "ব্যাপার")  # "I know why" does not ask
_STATES = "যে তা সেটা সেটি এটা এটাই না নেই এমন যত যেন হোক"
_FINITE = re.compile(nfc(r"(ছে|ছেন|ছি|ছিল|ছিলেন|ছিলাম|লেন|লাম|বেন|তেন|তাম|েনি|য়নি|ননি)$"))
_NOT_FINITE = "কাছে গাছে মাছে পাছে পিছে মাছি ইসলাম সালাম কলাম নিলাম গোলাম লেন"
_VERB_ENDS = (
    "হয় হলো হল নেই নয় যায় পায় দেয় নেয় খায় চায় করেন থাকে থাকেন পারে পারেন আসে আসেন বলেন হন হতো করল করলো দিল নিল গেল এলো পেল হোক যান করব করি"
)
_MAYBE_ENDS = "করে বলে দেখে পড়ে"  # also "having done"
_STOPS = "।॥!?…"


def _table(text: str) -> dict[str, str]:
    return {a: b.replace("_", " ") for a, b in (p.split("=") for p in nfc(text).split())}


def _set(text: str) -> frozenset[str]:
    return frozenset(nfc(text).split())


_VERBS_N = {nfc(k): [nfc(x) for x in v] for k, v in _VERBS.items()}
_SAME_N = {nfc(k): nfc(v) for k, v in _SAME.items()}
PAIRS = _pairs()
OLD = {nfc(k): nfc(v) for k, v in _old_verbs().items()} | _table(_OLD_WORDS)
BOOKISH = _table(_BOOKISH)
_JOINS, _RELATIVES = ({nfc(k): nfc(v) for k, v in d.items()} for d in (_JOIN, _AFTER_COMMA))
_OPEN = sorted((nfc(o).split() for o in _OPENERS), key=len, reverse=True)
_ASK, _REPORT = frozenset(map(nfc, _ASKS)), tuple(map(nfc, _REPORTS))
_SAY, _MORE = tuple(map(nfc, _SAYS)), _set(_NEEDS_MORE)
_STATE, _NOT, _MAYBE = _set(_STATES), _set(_NOT_FINITE), _set(_MAYBE_ENDS)
_OLD_END = re.compile(nfc(r"(িল|িবে|িব|িত)$"))
_ENDS = (
    _set(_VERB_ENDS)
    | {f for v in _VERBS_N.values() for i, f in enumerate(v) if i >= _HE and i != 30 and f != v[_PART]}
    | {w for a, b in OLD.items() if _OLD_END.search(a) for w in (a, b)}
)
# Set phrases and names in which the bookish word has to stay: (word, neighbour)
_KEEP = {
    tuple(nfc(p).split("+"))
    for p in [
        "জাতির+পিতা",
        "জাতির+পিতার",
        "জাতির+পিতাকে",
        "ভারত+মাতার",
        "বঙ্গ+মাতার",
        "ক্ষুদ্র+ঋণ",
        "ক্ষুদ্র+ঋণের",
        "ক্ষুদ্র+নৃগোষ্ঠী",
        "ক্ষুদ্র+নৃগোষ্ঠীর",
        "ক্ষুদ্র+নৃ",
        "ক্ষুদ্র+জাতিগোষ্ঠী",
        "ক্ষুদ্র+জাতিগোষ্ঠীর",
        "ক্ষুদ্র+ও",
        "মূল্য+সংযোজন",
        "ক্রয়+বিক্রয়",
        "ক্রয়+বিক্রয়ের",
        "ক্রয়+ও",
        "ধর্ম+গ্রন্থ",
    ]
}
_PRESENT = frozenset(f for v in _VERBS_N.values() for f in v[_HE : _HE + 3]) | _set(
    "জানে জানেন জানি পড়ে পড়েন পড়ি রাখে রাখেন রাখি চলে চলেন"
)
_PRESENT -= _set("বাড়ি নামি পরি কমি")  # বাড়ি নাই: not at home
_NAI, _NA = nfc("নাই"), nfc("না")
_BE_ABLE = tuple(nfc(x) for x in ("পার", "চা", "হবে", "হয়", "থাক", "দে", "লাগ", "গেল", "হলে", "না"))

_WORD = re.compile(r"[^\s।॥]*[।॥]+[\"'’”)\]]*|[^\s।॥]+")  # "ঘটে।অভিযোগ" is two words
_CORE = re.compile(r"[^\W_](?:.*[^\W_])?[\u0981-\u0983\u09bc-\u09cd\u09d7]*", re.S)


@dataclass(frozen=True)
class _Word:
    start: int  # without the marks around it
    end: int
    core: str
    before: str
    after: str


def _words(text: str) -> list[_Word]:
    out = []
    for m in _WORD.finditer(text):
        raw = m.group()
        c = _CORE.search(raw)
        a, b = c.span() if c else (len(raw), len(raw))
        out.append(_Word(m.start() + a, m.start() + b, nfc(raw[a:b]), raw[:a], raw[b:]))
    return out


def _sentences(text: str, words: list[_Word]) -> Iterator[tuple[int, int]]:
    """Ranges of words. A full stop after a short form such as ড. does not end a sentence."""
    first = 0
    for i, w in enumerate(words):
        last = i + 1 == len(words)
        stop = any(c in w.after for c in _STOPS) or ("." in w.after and len(w.core) > 2 and w.core + "." not in SHORT)
        if last or stop or "\n" in text[w.end : words[i + 1].start]:
            yield first, i + 1
            first = i + 1


def _ends_clause(words: list[_Word], i: int, strict: bool = False) -> bool:
    """Does a complete statement end with this word? strict: leave out forms that also mean "having done"."""
    w = words[i].core
    if w == _NA and i and not words[i - 1].after:
        return _ends_clause(words, i - 1, True)
    return w in _ENDS or (w not in _NOT and bool(_FINITE.search(w))) or (not strict and w in _MAYBE)


@lru_cache(2000)  # asked again for every paragraph after each change
def suggest(text: str) -> tuple[Suggestion, ...]:
    """Suggestions for one paragraph, in reading order. No two with a replacement touch the same letters."""
    words = _words(text)
    out: list[Suggestion] = []
    taken = [False] * len(words)
    old = any(_look(OLD, w.core) and w.core != _DIYA for w in words)

    def add(a: int, b: int, new: str | None, kind: Kind, first: int, last: int, length: int = 0) -> None:
        if new is None:
            out.append(Suggestion(a, b, text[a:b], None, kind, length))
        elif not any(taken[first : last + 1]):
            out.append(Suggestion(a, b, text[a:b], new, kind, length))
            for i in range(first, last + 1):
                taken[i] = True

    for a, b in _sentences(text, words):
        _split_long(text, words, a, b, add)
        for i in range(a, b):
            if words[i].core != _DIYA or old:  # দিয়া is also a name
                _swap(words, i, b, add)
        _marks(text, words, a, b, add)
    return tuple(sorted(out, key=lambda s: (s.start, s.end)))


def _swap(words: list[_Word], i: int, stop: int, add) -> None:  # type: ignore[no-untyped-def]
    w = words[i]
    after = words[i + 1] if i + 1 < stop else None
    if after and not w.after and not after.before and (hit := PAIRS.get((w.core, after.core))):
        ends = bool(after.after) or i + 2 >= stop or words[i + 2].core in _JOINS
        add(w.start, after.end, hit[1] if ends else hit[0], "word", i, i + 1)
    elif w.core == _NAI:
        if i and not words[i - 1].after and words[i - 1].core in _PRESENT:
            add(words[i - 1].end, w.end, nfc("নি"), "old", i, i)  # করে নাই, করেনি
        else:
            add(w.start, w.end, nfc("নেই"), "old", i, i)
    elif w.core.rstrip(_TOO) == _HOITE:
        able = after is not None and not w.after and after.core.startswith(_BE_ABLE)
        add(w.start, w.end, (nfc("হতে") if able else nfc("থেকে")) + w.core[len(_HOITE) :], "old", i, i)
    elif new := _look(OLD, w.core):
        add(w.start, w.end, new, "old", i, i)
    elif (new := _look(BOOKISH, w.core)) and not _fixed(words, i):
        add(w.start, w.end, new, "word", i, i)


_HOITE = nfc("হইতে")
_TOO = "ইও"  # করিয়াই, তাহারও: the ending stays


def _look(table: dict[str, str], word: str) -> str | None:
    return table.get(word) or (table[word[:-1]] + word[-1] if word[-1:] in _TOO and word[:-1] in table else None)


_DIYA, _NIKOT, _OF = nfc("দিয়া"), nfc("নিকট"), nfc("র")


def _fixed(words: list[_Word], i: int) -> bool:
    """Is this word part of a name or a set phrase?"""
    near = [words[j].core if 0 <= j < len(words) else "" for j in (i - 1, i, i + 1)]
    return (
        (near[0], near[1]) in _KEEP or (near[1], near[2]) in _KEEP
        or (near[1] == _NIKOT and not near[0].endswith(_OF))  # তার নিকট, but not নিকট আত্মীয়
    )  # fmt: skip


def _split_long(text: str, words: list[_Word], a: int, b: int, add) -> None:  # type: ignore[no-untyped-def]
    """Offer the break nearest the middle, at a place where one statement is over and the next begins."""
    n = b - a
    if n <= LONG:
        return
    best: tuple[float, int, str] | None = None
    waiting = any(w.core in _MORE for w in words[a : a + 3])
    for i in range(a + 4, b - 3):  # i begins the second sentence
        before, w = words[i - 1], words[i]
        if before.core in _MORE:
            waiting = True
        if waiting or (before.after and (w.before or any(x.core.startswith(_SAY) for x in words[i - 2 : i]))):
            continue
        if w.core in _JOINS and words[i + 1].core not in _MORE and before.after in ("", ",", ";") and _ends_clause(words, i - 1):
            new = f"। {_JOINS[w.core]}"
        elif before.after in (",", ";") and w.core in _RELATIVES and not words[i + 1].core.startswith(_RELATIVES[w.core]):
            new = f"। {_RELATIVES[w.core]}"
        elif before.after == ";" and _ends_clause(words, i - 1):
            new = "।"  # not at a comma: "মনে রাখতে হবে, …" needs what follows, and there is no telling that apart
        else:
            continue
        far = abs(i - a - n / 2)
        if best is None or far < best[0]:
            best = (far, i, new)
    if best is None:
        add(words[a].start, words[b - 1].end, None, "long", a, a, n)
        return
    _, i, new = best
    end = words[i].end if len(new) > 1 else words[i - 1].end + len(words[i - 1].after)
    add(words[i - 1].end, end, new, "long", i, i, n)


def _marks(text: str, words: list[_Word], a: int, b: int, add) -> None:  # type: ignore[no-untyped-def]
    cores, last = [w.core for w in words[a:b]], words[b - 1]
    for o in _OPEN:
        k = a + len(o) - 1
        if cores[: len(o)] == o:
            if k + 1 < b and not any(w.after for w in words[a : k + 1]):
                add(words[k].end, words[k].end, ",", "comma", k, k)
            break
    if (
        "।" in last.after
        and 2 < b - a <= 10
        and any(c in _ASK for c in cores)
        and not any(c in _STATE or c.startswith(_REPORT) for c in cores)
    ):
        at = last.end + last.after.index("।")
        add(at, at + 1, "?", "question", b - 1, b - 1)
    elif b == len(words) and b - a > 3 and last.core and not last.after:
        add(last.end, last.end, "।", "stop", b - 1, b - 1)
