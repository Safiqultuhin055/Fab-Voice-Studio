"""Turns written Bangla (digits, years, money, dates, short forms) into the words a voice should say.

Port of prototype/normalize.js. Raise VERSION whenever output can change: it is part of the audio cache key.
"""

from __future__ import annotations

import re
import unicodedata

from ..domain.models import Token

VERSION = "1"
Lexicon = dict[str, str]


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


UNITS = nfc(
    """শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ
    বিশ একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ
    চল্লিশ একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ পঞ্চাশ একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন আটান্ন ঊনষাট
    ষাট একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর সত্তর একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি
    আশি একাশি বিরাশি তিরাশি চুরাশি পঁচাশি ছিয়াশি সাতাশি অষ্টাশি ঊননব্বই নব্বই একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই"""
).split()
MONTHS = nfc("জানুয়ারি ফেব্রুয়ারি মার্চ এপ্রিল মে জুন জুলাই আগস্ট সেপ্টেম্বর অক্টোবর নভেম্বর ডিসেম্বর").split()
ORDINALS = {
    nfc(k): nfc(v)
    for k, v in {
        "১ম": "প্রথম",
        "২য়": "দ্বিতীয়",
        "৩য়": "তৃতীয়",
        "৪র্থ": "চতুর্থ",
        "৫ম": "পঞ্চম",
        "৬ষ্ঠ": "ষষ্ঠ",
        "৭ম": "সপ্তম",
        "৮ম": "অষ্টম",
        "৯ম": "নবম",
        "১০ম": "দশম",
    }.items()
}
SHORT = {
    nfc(k): nfc(v)
    for k, v in {
        "ডা.": "ডাক্তার",
        "ড.": "ডক্টর",
        "মো.": "মোহাম্মদ",
        "মোঃ": "মোহাম্মদ",
        "লি.": "লিমিটেড",
        "কি.মি.": "কিলোমিটার",
        "কিমি": "কিলোমিটার",
        "কেজি": "কিলোগ্রাম",
        "সে.মি.": "সেন্টিমিটার",
    }.items()
}
YEAR_WORDS = tuple(nfc(w) for w in ("সাল", "খ্রিস্টাব্দ"))

_TAG = r"\[[A-Za-z][^\[\]\n]{0,40}\]"
_WORD = re.compile(rf"{_TAG}|(?:(?!{_TAG})\S)+")
_IS_TAG = re.compile(rf"^{_TAG}$")
_SHELL = re.compile(r"""^([“"'‘(\[]*)(.*?)([।,.!?;:’'”")\]…—-]*)$""", re.S)
_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_AMOUNT = r"[0-9][0-9,]*(?:\.[0-9]+)?"


def number(n: int) -> str:
    if n < 100:
        return UNITS[n]
    out: list[str] = []
    for size, word in ((10_000_000, "কোটি"), (100_000, "লাখ"), (1000, "হাজার")):
        q, n = divmod(n, size)
        if q:
            out.append(f"{number(q)} {word}")
    if n >= 100:
        out.append(UNITS[n // 100] + "শো")
        n %= 100
    if n:
        out.append(UNITS[n])
    return " ".join(out)


def year(n: int) -> str:
    if 1100 <= n < 2000:
        return UNITS[n // 100] + "শো" + (f" {UNITS[n % 100]}" if n % 100 else "")
    return number(n)


def _each(digits: str) -> str:
    return " ".join(UNITS[int(d)] for d in digits)


def _amount(text: str) -> str:
    whole, _, part = text.replace(",", "").partition(".")
    return number(int(whole)) + (f" দশমিক {_each(part)}" if part else "")


def _word(core: str, following: str) -> tuple[str, str] | None:
    if core in ORDINALS:
        return ORDINALS[core], "ordinal"
    a = core.translate(_DIGITS)
    if (m := re.fullmatch(r"([0-9]{1,2})[/-]([0-9]{1,2})[/-]([0-9]{4})", a)) and 1 <= int(m[2]) <= 12 and 1 <= int(m[1]) <= 31:
        return f"{number(int(m[1]))} {MONTHS[int(m[2]) - 1]} {year(int(m[3]))}", "date"
    if (m := re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", a)) and int(m[1]) < 25 and int(m[2]) < 60:
        return number(int(m[1])) + "টা" + (f" {number(int(m[2]))} মিনিট" if int(m[2]) else ""), "time"
    if re.fullmatch(r"(\+?88)?01[0-9]{9}", a):
        return _each(a.replace("+", "")), "phone"
    if m := re.fullmatch(f"৳({_AMOUNT})", a):
        return _amount(m[1]) + " টাকা", "money"
    if m := re.fullmatch(f"({_AMOUNT})%", a):
        return _amount(m[1]) + " শতাংশ", "percent"
    if re.fullmatch(r"[0-9]{4}", a) and following.startswith(YEAR_WORDS):
        return year(int(a)), "year"
    if (m := re.fullmatch(rf"({_AMOUNT})([\u0980-\u09E5]*)", a)) and len(re.sub(r"[^0-9]", "", m[1])) <= 11:
        return _amount(m[1]) + ("ে" if m[2] == "শে" else m[2]), "number"
    return None


def written(text: str) -> list[str]:
    """The words of a text, one for each token `tokenize` makes of it."""
    return [m.group() for m in _WORD.finditer(text)]


def tokenize(text: str, language: str, lexicon: Lexicon | None = None, delivery_tags: bool = False) -> list[Token]:
    """One token per written word. Offsets point into `text` exactly as given."""
    spans = [(m.start(), m.end(), nfc(m.group())) for m in _WORD.finditer(text)]
    lex = {nfc(k).strip(): nfc(v).strip() for k, v in (lexicon or {}).items() if k.strip() and v.strip()}
    phrases = sorted((k.split() for k in lex if " " in k), key=len, reverse=True)
    out: list[Token] = []
    i = 0
    while i < len(spans):
        start, end, raw = spans[i]
        if _IS_TAG.match(raw):
            out.append(Token(start, end, raw, raw if delivery_tags else "", "tag"))
            i += 1
            continue
        if hit := _phrase(spans, i, phrases, lex):
            out += hit
            i += len(hit)
            continue
        following = spans[i + 1][2] if i + 1 < len(spans) else ""
        out.append(_token(start, end, raw, following, language, lex))
        i += 1
    return out


def _token(start: int, end: int, raw: str, following: str, language: str, lex: Lexicon) -> Token:
    if raw in lex:
        return Token(start, end, raw, lex[raw], "dictionary")
    if language == "bn" and raw in SHORT:
        return Token(start, end, raw, SHORT[raw], "abbreviation")
    m = _SHELL.match(raw)
    before, core, after = m.groups() if m else ("", raw, "")
    if core in lex:
        return Token(start, end, raw, before + lex[core] + after, "dictionary")
    if language == "bn" and core and (hit := _word(core, following)):
        return Token(start, end, raw, before + hit[0] + after, hit[1])
    return Token(start, end, raw, raw, None)


def _phrase(spans: list[tuple[int, int, str]], i: int, phrases: list[list[str]], lex: Lexicon) -> list[Token]:
    """An entry of several words: the first word carries the spoken form, the others are silent partners."""
    for words in phrases:
        part = spans[i : i + len(words)]
        if len(part) < len(words):
            continue
        first = _SHELL.match(part[0][2])
        last = _SHELL.match(part[-1][2])
        cores = [
            first[1 + 1] + (first[3] if len(part) > 1 else "") if first else "",
            *(p[2] for p in part[1:-1]),
            (last[1] + last[2]) if last else "",
        ]
        if cores == words and first and last:
            spoken = first[1] + lex[" ".join(words)] + last[3]
            return [Token(s, e, r, spoken if n == 0 else "", "dictionary") for n, (s, e, r) in enumerate(part)]
    return []


def spoken(text: str, language: str = "bn", lexicon: Lexicon | None = None) -> str:
    return " ".join(t.spoken for t in tokenize(text, language, lexicon) if t.spoken)
