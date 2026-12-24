"""Sentence ends, judged on written words so that short forms do not end a sentence."""

from __future__ import annotations

import re

from ..domain.models import Token

_END = re.compile(r"[।.?!…]+[”\"’')\]]*$")
_SHORT_EN = {"dr.", "mr.", "mrs.", "ms.", "prof.", "st.", "vs.", "etc.", "e.g.", "i.e.", "no.", "jr.", "sr.", "u.s.", "u.k."}


def ends_sentence(token: Token) -> bool:
    if token.rule in ("abbreviation", "tag") or token.written.lower() in _SHORT_EN:
        return False
    return bool(_END.search(token.written))


def sentences(tokens: list[Token] | tuple[Token, ...]) -> list[list[int]]:
    """Token positions grouped by sentence."""
    out: list[list[int]] = [[]]
    for i, t in enumerate(tokens):
        out[-1].append(i)
        if ends_sentence(t):
            out.append([])
    return [s for s in out if s]


def paragraphs(text: str) -> list[str]:
    """Split pasted text on blank lines."""
    return [p.strip() for p in re.split(r"\r?\n[ \t]*(?:\r?\n[ \t]*)+", text) if p.strip()]
