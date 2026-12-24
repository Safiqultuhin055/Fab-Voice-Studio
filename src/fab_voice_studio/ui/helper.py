"""Helper tab: suggestions that make a Bangla script sound like someone talking. The user accepts or skips each one."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QPushButton, QWidget

from ..i18n import count, tr
from ..text.spoken import Suggestion
from .session import Studio
from .widgets import button, clear, column, frame, label, reveal, row

SHOWN = 30  # cards drawn at once; the next ones move up as these are dealt with
KINDS = {
    "old": "Old written form",
    "word": "Bookish word",
    "comma": "A short pause fits here",
    "question": "Sounds like a question",
    "stop": "No mark at the end",
}


def _around(text: str, a: int, b: int, inside: str, words: int = 3) -> str:
    """The words beside a place in the text, with `inside` put there."""
    before, after = text[:a], text[b:]
    head, tail = before.split(), after.split()
    left = before[len(before) - len(before.lstrip()) :] if len(head) <= words else "…" + before[_nth(before, -words) :]
    right = after if len(tail) <= words else after[: _nth(after, words)] + "…"
    return " ".join(f"{left}{inside}{right}".split())


def _nth(text: str, n: int) -> int:
    """Where the nth word ends, or for a negative number where the nth last word starts."""
    at, parts = 0, text.split()
    spans = []
    for p in parts:
        at = text.index(p, at)
        spans.append((at, at + len(p)))
        at += len(p)
    return spans[n - 1][1] if n > 0 else spans[n][0]


class SuggestionCard(QWidget):
    def __init__(self, host: Helper, block_id: str, text: str, s: Suggestion) -> None:
        super().__init__()
        self.block_id, self.suggestion, self._host = block_id, s, host
        size = count(s.words, tr("word"))
        self.kind = label(tr("Long sentence, {}").format(size) if s.kind == "long" else tr(KINDS[s.kind]), "quiet")
        if s.new is None:
            head = tr("Break it where you would breathe.")
            self.context = label(_around(text, s.start, s.start, "", 6), "quiet", wrap=True)
        elif s.kind in ("old", "word"):
            # নাই becomes a part of the word before it, so show that word too
            start = s.start if s.old[:1].strip() else text.rfind(" ", 0, s.start) + 1
            head = f"{text[start : s.end]} → {text[start : s.start]}{s.new}"
            self.context = label(_around(text, s.start, s.end, s.old), "quiet", wrap=True)
        else:
            head = _around(text, s.start, s.end, s.new)
            self.context = label()
            self.context.hide()
        self.head = label(head, "name", wrap=True)
        self.use = button(tr("Use"), lambda: host.use([self]), "go", "sm")
        self.see = button(tr("Show"), self.point, size="sm")
        self.skip = button(tr("Skip"), lambda: host.skip(self), size="sm")
        reveal(self.use, s.new is not None)
        for b, name in ((self.use, tr("Use: {}")), (self.see, tr("Show in the script: {}")), (self.skip, tr("Skip: {}"))):
            b.setAccessibleName(name.format(head))
        inner = column(
            self.kind, self.head, self.context, 6, row(self.use, self.see, self.skip, None, gap=6), gap=1, margins=(13, 10, 12, 12)
        )  # fmt: skip
        self.setLayout(row(frame("card", inner)))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def point(self) -> None:
        self._host.show_in_script(self.block_id, self.suggestion.start, self.suggestion.end)

    def mouseReleaseEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if self.rect().contains(e.position().toPoint()):
            self.point()


class Helper(QWidget):
    counted = Signal(int)

    def __init__(self, studio: Studio, show_in_script: Callable[[str, int, int], None]) -> None:
        super().__init__()
        self.setObjectName("plain")
        self._studio, self.show_in_script = studio, show_in_script
        self.cards: list[SuggestionCard] = []
        self.total = label(kind="h2")
        self.all = button("", self.use_all, size="sm")
        self.empty = label(kind="quiet", wrap=True)
        self.list = column(gap=10)
        self.more = label(kind="quiet")
        note = label(
            tr("Works on this PC, nothing is sent. It follows fixed rules and does not understand meaning, so read each one."),
            "quiet",
            wrap=True,
        )
        self.setLayout(
            column(row(self.total, None, self.all), self.empty, self.list, self.more, note, None, gap=12, margins=(20, 4, 16, 20))
        )
        self._soon = QTimer(self, singleShot=True, interval=350)
        self._soon.timeout.connect(self.sync)
        self._next: int | None = None
        studio.block_changed.connect(lambda _: self._soon.start())
        studio.rebuilt.connect(self.sync)
        self.sync()

    def showEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(e)
        self.sync()

    def sync(self) -> None:
        self._soon.stop()
        found = self._studio.suggestions()
        self.counted.emit(len(found))
        if not self.isVisible():
            return
        ready = sum(s.new is not None for _, s in found)
        texts = {b.id: b.text for b in self._studio.script.blocks}
        clear(self.list)
        self.cards = [SuggestionCard(self, b, texts[b], s) for b, s in found[:SHOWN]]
        for c in self.cards:
            self.list.addWidget(c)
        self.total.setText(count(len(found), tr("suggestion")))
        reveal(self.total, bool(found))
        self.all.setText(tr("Use all {}").format(ready))
        reveal(self.all, ready > 1)
        self.empty.setText(
            tr("Nothing to change. This script reads like someone talking.")
            if any(t.strip() for t in texts.values())
            else tr("Write or paste a script. Bookish words and sentences too long for one breath will show up here.")
        )
        reveal(self.empty, not found)
        self.more.setText(tr("{} more below these").format(len(found) - SHOWN))
        reveal(self.more, len(found) > SHOWN)
        if self._next is not None and self.cards:  # so pressing Space again goes on with the next one
            c = self.cards[min(self._next, len(self.cards) - 1)]
            first: QPushButton = c.use if c.suggestion.new is not None else c.skip
            first.setFocus()
        self._next = None

    def use(self, cards: list[SuggestionCard]) -> None:
        self._next = self.cards.index(cards[0]) if cards[0] in self.cards else None
        self._studio.use_suggestions([(c.block_id, c.suggestion) for c in cards])
        self.sync()

    def use_all(self) -> None:
        done = self._studio.use_suggestions(self._studio.suggestions())
        self.sync()
        if done:
            text = tr("{} made in the script.").format(count(done, tr("change")))
            self.window().toast.say(text, tr("Undo"), self._studio.doc.undo.undo)  # type: ignore[attr-defined]

    def skip(self, card: SuggestionCard) -> None:
        self._next = self.cards.index(card)
        self._studio.skip_suggestion(card.block_id, card.suggestion)
        self.sync()
