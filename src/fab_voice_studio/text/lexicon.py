"""Pronunciation list as CSV: language, written, spoken."""

from __future__ import annotations

import csv
import io

from ..domain.models import LANGUAGES, StudioError
from .normalizer import nfc

Entry = tuple[str, str, str]


def to_csv(entries: list[Entry]) -> str:
    out = io.StringIO(newline="")
    csv.writer(out).writerows([("language", "written", "spoken"), *entries])
    return out.getvalue()


def from_csv(text: str) -> list[Entry]:
    rows = [[nfc(c).strip() for c in r] for r in csv.reader(io.StringIO(text.lstrip("\ufeff"))) if any(c.strip() for c in r)]
    if rows and rows[0][0].lower() == "language":
        rows = rows[1:]
    for n, r in enumerate(rows, 1):
        if len(r) < 3 or r[0] not in LANGUAGES or not r[1] or not r[2]:
            raise StudioError(f"Row {n} needs three values: bn or en, the written word, and how to say it.")
    return [(r[0], r[1], r[2]) for r in rows]
