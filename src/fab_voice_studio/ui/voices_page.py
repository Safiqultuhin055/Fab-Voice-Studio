"""Every voice from every connected engine: search, compare, choose."""

from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QLineEdit, QWidget

from ..domain.models import LANGUAGES, Voice, VoiceRef
from ..i18n import count, tr
from ..services.voices import PREVIEW
from ..text.normalizer import nfc
from . import dialogs
from .player import Player
from .session import Studio
from .widgets import Centred, VoicePicture, button, clear, column, dress, frame, label, restyle, reveal, row, scroller, tool

PAGE = 40
SPOKEN_NAMES = {"bn": "bangla bengali বাংলা", "en": "english ইংরেজি"}


def combo(name: str, options: list[tuple[str, str]], on_change: Callable[[], object]) -> QComboBox:
    c = QComboBox()
    c.setAccessibleName(name)
    c.setToolTip(name)
    for key, text in options:
        c.addItem(text, key)
    c.currentIndexChanged.connect(lambda _: on_change())
    return c


class VoiceRow(QWidget):
    def __init__(self, host: VoiceList, voice: Voice) -> None:
        super().__init__()
        self.voice, self._host = voice, host
        ctx = host.studio.ctx
        caps = ctx.engines[voice.engine].capabilities(None)
        self.picture = VoicePicture()
        self.name, self.used = label(voice.name, "name"), label(tr("In use"), "badgein")
        place = ", ".join(x for x in (voice.region, voice.gender) if x) or tr("region and gender not stated")
        who = label(
            "\n".join(x for x in (f"{LANGUAGES[voice.language]}, {place}", ", ".join(voice.tags[:4])) if x), "quiet", wrap=True
        )
        self.hz = label(kind="quiet")
        self.info = label(kind="quiet", wrap=True)
        badge = label(f"{ctx.engines[voice.engine].name}, {tr('online') if caps.needs_network else tr('offline')}", "badge")
        self.hear = tool("play", "", lambda: host.hear(voice))
        self.heart = tool("heart", tr("Favourite"), self._favourite)
        self.compare = QCheckBox(tr("Compare"))
        self.compare.toggled.connect(lambda on: host.tick(voice, on))
        reveal(self.compare, host.pick is None)
        self.use = button(tr("Use"), lambda: host.choose(voice), "go", "sm")
        inner = QGridLayout()
        inner.setContentsMargins(0, 11, 6, 11)
        inner.setHorizontalSpacing(16)
        inner.addWidget(self.picture, 0, 0)
        inner.addLayout(column(row(self.name, self.used, None, gap=8), who, gap=0), 0, 1)
        inner.addLayout(column(row(badge, self.hz, None, gap=8), self.info, None, gap=2), 0, 2)
        inner.addLayout(row(self.hear, self.heart, self.compare, 6, self.use, gap=2), 0, 3)
        inner.setColumnStretch(1, 5)
        inner.setColumnStretch(2, 5)
        self.setLayout(row(frame("row", inner)))
        self.refresh()

    def refresh(self) -> None:
        h, v = self._host, self.voice
        ctx, p = h.studio.ctx, h.player
        facts, why = ctx.book.facts(v.ref), ctx.policy.reason(v.ref, v.language)
        self.picture.show_facts(facts)
        self.hz.setText(f"{facts.hz} Hz" if facts.hz else tr("Pitch measured on first play"))
        self.info.setText(why or v.licence.split(". ")[0].rstrip("."))
        self.info.setToolTip(v.licence)
        restyle(self.info, kind="warn" if why else "quiet")
        mine = h.current(v) == v.ref
        reveal(self.used, mine)
        self.use.setEnabled(not mine and not why)
        playing = p.preview == v
        restyle(self.name, kind="warnname" if playing else "name")
        dress(self.hear, "stop" if playing else "play", "hot" if playing else "mute")
        self.hear.setToolTip(
            tr("Preparing…") if playing and p.preview_waiting else tr("Stop") if playing else tr("Hear {}").format(v.name)
        )
        self.hear.setAccessibleName(self.hear.toolTip())
        self.hear.setEnabled(playing or not why)
        liked = v.ref in h.liked
        dress(self.heart, "heart", "hot" if liked else "mute", filled=liked)
        self.compare.blockSignals(True)
        self.compare.setChecked(v in h.ticked)
        self.compare.setEnabled(not why)
        self.compare.blockSignals(False)

    def _favourite(self) -> None:
        on = self.voice.ref not in self._host.liked
        self._host.studio.ctx.shelf.set_favourite(self.voice.ref, on)
        (self._host.liked.add if on else self._host.liked.discard)(self.voice.ref)
        self.refresh()


class VoiceList(QWidget):
    """Used by the Voices page and by the picker over Studio (when `pick` is given)."""

    ticked_changed = Signal()

    def __init__(
        self, studio: Studio, player: Player, choose: Callable[[Voice], object], pick: Callable[[], VoiceRef] | None = None
    ) -> None:
        super().__init__()
        self.studio, self.player, self.choose, self.pick = studio, player, choose, pick
        self.liked, self.ticked, self.rows = studio.ctx.shelf.favourites(), [], []  # type: ignore[var-annotated]
        self._limit = PAGE
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search by name, country or style"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self.fill())
        self.language = combo(tr("Language"), [("", tr("All languages")), *((k, tr(v)) for k, v in LANGUAGES.items())], self.fill)
        self.gender = combo(
            tr("Gender"),
            [("", tr("Any gender")), ("Female", tr("Female")), ("Male", tr("Male")), ("?", tr("Not stated"))],
            self.fill,
        )
        self.engine = combo(
            tr("Engine"),
            [("", tr("All engines")), *((k, e.name) for k, e in studio.ctx.engines.items()), ("*", tr("Favourites"))],
            self.fill,
        )
        self.order = combo(
            tr("Order"),
            [("name", tr("By name")), ("low", tr("Lowest pitch first")), ("high", tr("Highest pitch first"))],
            self.fill,
        )
        reveal(self.language, pick is None)
        head = row(self.search, self.language, self.gender, self.engine, self.order, gap=10)
        head.setStretch(0, 1)
        self.list = column(gap=0)
        self.more = button(tr("Show more"), self._more)
        self.empty = label(kind="quiet", wrap=True)
        self.setLayout(column(head, self.list, self.empty, row(self.more, None), gap=10))
        player.preview_changed.connect(self.refresh)
        studio.settings_changed.connect(self.refresh)
        self.fill()

    def current(self, v: Voice) -> VoiceRef:
        if self.pick:
            return self.pick()
        doc = self.studio.docs.get(v.language)
        return doc.script.voice if doc else self.studio.ctx.open_script(v.language).voice

    def matches(self) -> list[Voice]:
        ctx, words = self.studio.ctx, nfc(self.search.text()).lower().split()
        gender, engine, order = self.gender.currentData(), self.engine.currentData(), self.order.currentData()

        def fits(v: Voice) -> bool:
            if gender and (v.gender is not None if gender == "?" else v.gender != gender):
                return False
            if engine and (v.ref not in self.liked if engine == "*" else v.engine != engine):
                return False
            hay = (
                " ".join((v.name, v.region or "", v.gender or "", *v.tags, SPOKEN_NAMES[v.language], ctx.engines[v.engine].name))
                .lower()
                .split()
            )
            return all(any(h.startswith(w) for h in hay) for w in words)

        found = [v for v in ctx.book.all(self.studio.language if self.pick else self.language.currentData()) if fits(v)]

        def pitch(v: Voice) -> int:
            return ctx.book.facts(v.ref).hz or 0

        if order == "low":
            return sorted(found, key=lambda v: pitch(v) or 9999)
        if order == "high":
            return sorted(found, key=lambda v: -pitch(v))
        return sorted(
            found,
            key=lambda v: (
                v.language,
                v.ref != self.current(v),
                v.engine,
                (v.region or "~") != "Bangladesh",
                re.sub(r"\d+", lambda m: m.group().zfill(4), v.name),  # speaker 2 before speaker 10
                v.id,
            ),
        )

    def fill(self) -> None:
        self._limit = PAGE
        self._draw()

    def _more(self) -> None:
        self._limit += PAGE
        self._draw()

    def _draw(self) -> None:
        found = self.matches()
        clear(self.list)
        self.rows = [VoiceRow(self, v) for v in found[: self._limit]]
        for r in self.rows:
            self.list.addWidget(r)
        reveal(self.more, len(found) > self._limit)
        self.more.setText(tr("Show more ({} left)").format(len(found) - self._limit))
        reveal(self.empty, not found)
        self.empty.setText(
            tr("No voice matches. Clear the search or the filters.")
            if self.studio.ctx.book.all()
            else tr("No voices loaded yet.")
        )

    def refresh(self) -> None:
        for r in self.rows:
            r.refresh()

    def hear(self, v: Voice) -> None:
        if self.player.preview == v:
            self.player.stop_preview()
        elif dialogs.may_contact(self, self.studio.ctx, v.engine):
            self.player.play_previews([v])

    def tick(self, v: Voice, on: bool) -> None:
        if on:
            if self.ticked and self.ticked[0].language != v.language:
                self.ticked.clear()
            self.ticked = [*self.ticked, v][-3:]
        elif v in self.ticked:
            self.ticked.remove(v)
        self.refresh()
        self.ticked_changed.emit()


class VoicesPage(QWidget):
    def __init__(self, studio: Studio, player: Player, use: Callable[[Voice], object]) -> None:
        super().__init__()
        self.setObjectName("page")
        self._studio, self._player = studio, player
        self.intro = label(kind="quiet", wrap=True)
        self.list = VoiceList(studio, player, use)
        page = Centred(1160)
        page.body.addWidget(label(tr("Voices"), "h1"))
        page.body.addWidget(self.intro)
        page.body.addWidget(self.list)
        page.body.addStretch(1)
        self.names, self.line = label(kind="label"), label()
        self.play = button("", self._compare, size="sm", icon_name="play")
        self.tray = frame(
            "tray",
            row(
                column(self.names, self.line, gap=0),
                None,
                self.play,
                button(tr("Clear"), self._clear, size="sm"),
                gap=10,
                margins=(16, 10, 14, 10),
            ),
        )
        holder = QWidget()
        holder.setLayout(row(self.tray, margins=(24, 6, 24, 12)))
        self.setLayout(column(scroller(page), holder, gap=0))
        self.list.ticked_changed.connect(self._tray)
        self._tray()

    def refresh(self) -> None:
        book = self._studio.ctx.book
        n = {lang: len(book.all(lang)) for lang in LANGUAGES}
        self.intro.setText(
            tr("{} and {} from the engines on this PC. The colour of each picture is measured pitch.").format(
                count(n["bn"], tr("Bangla voice")), count(n["en"], tr("English voice"))
            )
        )
        self.list.fill()

    def _tray(self) -> None:
        v = self.list.ticked
        reveal(self.tray, bool(v))
        if v:
            self.names.setText(", ".join(x.name for x in v))
            self.line.setText(PREVIEW[v[0].language])
            self.play.setEnabled(len(v) > 1)
            self.play.setText(tr("Play one after another") if len(v) > 1 else tr("Pick one more"))

    def _compare(self) -> None:
        if all(dialogs.may_contact(self, self._studio.ctx, e) for e in {v.engine for v in self.list.ticked}):
            self._player.play_previews(self.list.ticked)

    def _clear(self) -> None:
        self.list.ticked.clear()
        self.list.refresh()
        self._tray()
