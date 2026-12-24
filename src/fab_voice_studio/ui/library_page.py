"""Finished audio with its script and settings."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QGridLayout, QLineEdit, QWidget

from ..audio.process import Track
from ..context import Context
from ..domain.models import LANGUAGES, StudioError, VoiceRef
from ..i18n import clock, tr
from ..storage.repositories import Render
from .player import Player
from .side_panel import when
from .voices_page import combo
from .widgets import Centred, VoicePicture, button, clear, column, dress, frame, label, reveal, row, scroller, tool

PAGE = 50


class LibraryPage(QWidget):
    def __init__(
        self,
        ctx: Context,
        player: Player,
        said: Callable[..., None],
        reuse: Callable[[Render], object],
        export: Callable[[Track], object],
    ) -> None:
        super().__init__()
        self.setObjectName("page")
        self._ctx, self._player, self._said, self._reuse, self._export = ctx, player, said, reuse, export
        self._limit = PAGE
        self._playing: str = ""
        self._buttons: dict[str, QWidget] = {}
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search names, scripts and voices"))
        self.search.setClearButtonEnabled(True)
        self._soon = QTimer(self, singleShot=True, interval=150)
        self._soon.timeout.connect(self.fill)
        self.search.textChanged.connect(lambda _: self._soon.start())
        self.language = combo(tr("Language"), [("", tr("All languages")), *((k, tr(v)) for k, v in LANGUAGES.items())], self.fill)
        self.date = combo(
            tr("Date"),
            [(0, tr("Any time")), (1, tr("Last 24 hours")), (7, tr("Last 7 days")), (30, tr("Last 30 days"))],
            self.fill,
        )  # type: ignore[list-item]
        head = row(self.search, self.language, self.date, gap=10)
        head.setStretch(0, 1)
        self.list = column(gap=0)
        self.empty = label(kind="quiet", wrap=True)
        self.more = button(tr("Show more"), self._more)
        page = Centred(1160)
        for w in (
            label(tr("Library"), "h1"),
            label(tr("Every generation keeps its script, voices and settings, so you can reopen it later."), "quiet", wrap=True),
        ):
            page.body.addWidget(w)
        page.body.addLayout(head)
        page.body.addLayout(self.list)
        page.body.addWidget(self.empty)
        page.body.addLayout(row(self.more, None))
        page.body.addStretch(1)
        self.setLayout(column(scroller(page)))
        player.changed.connect(self._icons)

    def refresh(self) -> None:
        self.fill()

    def fill(self) -> None:
        self._limit = PAGE
        self._draw()

    def _more(self) -> None:
        self._limit += PAGE
        self._draw()

    def _draw(self) -> None:
        days = self.date.currentData()
        since = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="milliseconds") if days else ""
        found = self._ctx.library.renders.search(self.search.text(), self.language.currentData(), since, self._limit + 1)
        clear(self.list)
        self._buttons = {}
        for r in found[: self._limit]:
            self.list.addWidget(self._row(r))
        reveal(self.more, len(found) > self._limit)
        reveal(self.empty, not found)
        filtered = bool(self.search.text() or days or self.language.currentData())
        self.empty.setText(
            tr("Nothing matches.") if filtered else tr("No audio yet. Generate something in Studio and it will be kept here.")
        )
        self._icons()

    def _row(self, r: Render) -> QWidget:
        name = QLineEdit(r.title)
        name.setProperty("kind", "title")
        name.setAccessibleName(tr("Name"))
        name.editingFinished.connect(lambda: self._rename(r, name))
        here = r.path.exists()
        left = column(
            name,
            label(
                "   " + (self._made_by(r) if here else tr("File not found. It was moved or deleted outside the app.")),
                "quiet" if here else "warn",
            ),
            gap=0,
        )
        info = label(f"{LANGUAGES[r.language]}, {clock(r.duration)}, {r.preset}\n{when(r.created_at)}", "quiet")
        if here:
            play = tool("play", tr("Play"), lambda: self._play(r))
            self._buttons[r.id] = play
            actions = row(play, tool("save", tr("Export"), lambda: self._with_track(r, self._export)), gap=2)
        else:
            actions = row(button(tr("Locate"), lambda: self._locate(r), size="sm"), gap=2)
        actions.addSpacing(6)
        actions.addWidget(button(tr("Reuse script"), lambda: self._reuse(r), size="sm"))
        actions.addWidget(tool("bin", tr("Delete") if here else tr("Remove from the list"), lambda: self._delete(r)))
        inner = QGridLayout()
        inner.setContentsMargins(0, 10, 6, 10)
        inner.setHorizontalSpacing(16)
        inner.addWidget(VoicePicture(self._ctx.book.facts(VoiceRef(*r.blocks[0]["voice"])) if r.blocks else None), 0, 0)
        inner.addLayout(left, 0, 1)
        inner.addWidget(info, 0, 2)
        inner.addLayout(actions, 0, 3)
        inner.setColumnStretch(1, 5)
        inner.setColumnStretch(2, 3)
        return frame("row", inner)

    def _made_by(self, r: Render) -> str:
        names = [e.name for key, e in self._ctx.engines.items() if key in r.engines.split(", ")]
        return f"{r.voices} ({', '.join([*names, *([r.models] if r.models else [])])})"

    def _icons(self) -> None:
        for key, b in self._buttons.items():
            on = self._player.playing and key == self._playing and self._player.track is self._loaded
            dress(b, "pause" if on else "play", "hot" if on else "mute")  # type: ignore[arg-type]

    _loaded: Track | None = None

    def _with_track(self, r: Render, use: Callable[[Track], object]) -> None:
        try:
            use(self._ctx.library.track(r))
        except (StudioError, OSError) as e:
            self._said(str(e))
            self.fill()

    def _play(self, r: Render) -> None:
        if self._playing == r.id and self._loaded and self._player.track is self._loaded:
            self._player.toggle()
            return

        def start(t: Track) -> None:
            self._playing, self._loaded = r.id, t
            self._player.load(t)
            self._player.play()

        self._with_track(r, start)

    def _rename(self, r: Render, box: QLineEdit) -> None:
        title = box.text().strip()
        if not title:
            box.setText(r.title)
        elif title != r.title:
            self._ctx.library.renders.rename(r.id, title)
            r.title = title

    def _locate(self, r: Render) -> None:
        found, _ = QFileDialog.getOpenFileName(
            self, tr("Find {}").format(r.title), str(self._ctx.output_dir()), tr("Audio (*.wav *.mp3)")
        )
        if found:
            self._ctx.library.renders.relocate(r.id, Path(found))
            self.fill()

    def _delete(self, r: Render) -> None:
        if self._playing == r.id and self._player.track is self._loaded:
            self._player.load(None)
        self._ctx.library.delete(r.id)
        self.fill()

        def undo() -> None:
            self._ctx.library.restore(r.id)
            self.fill()

        self._said(tr("Moved to the Recycle Bin."), tr("Undo"), undo, self._ctx.library.empty)
