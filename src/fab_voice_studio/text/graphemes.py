"""Letters as a reader counts them. স্ক্রি is one letter here, though it is six code points."""

from __future__ import annotations

import regex

# \X alone splits Bangla conjuncts, so a virama is told to bind the next consonant into the same letter.
_MARKS = r"(?:(?!\u09CD)\p{M})*"
_LETTER = regex.compile(rf"\p{{Bengali}}{_MARKS}(?:\u09CD\u200D?\p{{Bengali}}{_MARKS})*(?:\u09CD\u200C?)?|\X")


def letters(text: str) -> list[str]:
    return _LETTER.findall(text)


def width(text: str) -> int:
    return len(letters(text))
