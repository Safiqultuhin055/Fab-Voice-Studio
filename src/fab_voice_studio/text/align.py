"""Links an engine's timing events back to written words.

Events are matched by letters, never by counting: Edge reports "In 1997" as one event, and a written "৬০%" is spoken as two words.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence

from ..domain.models import Timing, Token

Event = tuple[str, float, float]  # text, start, end
_KEEP = re.compile(r"[^\w\u0980-\u09ff]")


def _bare(text: str) -> str:
    return _KEEP.sub("", text).replace("_", "").lower()


def align(tokens: Sequence[Token], events: Sequence[Event]) -> list[Timing] | None:
    """One timing per token, or None when the texts differ too much to trust."""
    heard, spans = "", []
    for text, start, end in events:
        bare = _bare(text)
        if bare:
            spans.append((len(heard), len(heard) + len(bare), start, end))
            heard += bare
    said = "".join(_bare(t.spoken) for t in tokens)
    if not heard or not said:
        return None
    where = _positions(said, heard)
    if where is None:
        return None

    def at(position: int, closing: bool) -> float:
        for a, b, start, end in spans:
            if a <= position < b or (closing and position == b):
                return start + (end - start) * (position - a) / (b - a)
        return spans[-1][3]

    out: list[Timing] = []
    pos, last = 0, Timing(spans[0][2], spans[0][2])
    for t in tokens:
        n = len(_bare(t.spoken))
        if n == 0:  # a dash, a silent tag, or the rest of a phrase
            out.append(last if t.rule == "dictionary" else Timing(last.end, last.end))
            continue
        start, end = at(where[pos], False), at(where[pos + n - 1] + 1, True)
        last = Timing(round(start, 3), round(max(end, start), 3))
        out.append(last)
        pos += n
    return out


def _positions(said: str, heard: str) -> list[int] | None:
    if said == heard:
        return list(range(len(said)))
    m = difflib.SequenceMatcher(None, said, heard, autojunk=False)
    if m.ratio() < 0.9:
        return None
    where, last = [0] * len(said), 0
    known = {a + k: b + k for a, b, n in m.get_matching_blocks() for k in range(n)}
    for i in range(len(said)):
        last = known.get(i, last)
        where[i] = min(last, len(heard) - 1)
    return where
