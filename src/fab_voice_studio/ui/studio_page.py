"""Studio: script on the left, voice on the right."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QMenu, QProgressBar, QVBoxLayout, QWidget

from ..domain.documents import Block, new_id
from ..domain.models import VoiceRef
from ..i18n import clock, count, tr
from ..text.graphemes import width
from . import dialogs
from .block import BlockView
from .helper import Helper
from .player import Player
from .session import Progress, Studio
from .side_panel import SidePanel
from .widgets import Centred, Segmented, button, column, frame, label, restyle, reveal, row, scroller, tool

MODES = [("hybrid", "Hybrid"), ("online", "Online only"), ("offline", "Offline only")]


class StudioPage(QWidget):
    voice_wanted = Signal(str)  # paragraph id, or "" for the whole script

    def __init__(self, studio: Studio, player: Player, open_settings: Callable[[], None]) -> None:
        super().__init__()
        self.setObjectName("studio")
        self.studio, self._player, self._ctx = studio, player, studio.ctx
        self.views: dict[str, BlockView] = {}

        self.title = QLineEdit()
        self.title.setObjectName("title")
        self.title.setProperty("kind", "title")
        self.title.setAccessibleName(tr("Script name"))
        self.title.textEdited.connect(studio.set_title)
        self.scripts = tool("file", tr("New or earlier scripts"))
        self.scripts.setPopupMode(self.scripts.ToolButtonPopupMode.InstantPopup)
        self._menu = QMenu(self.scripts)
        self._menu.aboutToShow.connect(self._fill_menu)
        self.scripts.setMenu(self._menu)
        self.languages = Segmented([("bn", "বাংলা"), ("en", "English")], studio.language)
        self.languages.setFixedWidth(170)
        self.languages.picked.connect(self._language)
        self.dot, self.mode = label("●", "ok"), QComboBox()
        self.mode.setAccessibleName(tr("Mode"))
        for key, name in MODES:
            self.mode.addItem(tr(name), key)
        self.mode.activated.connect(lambda _: self._mode())
        top = frame(
            "topbar", row(self.scripts, self.title, self.languages, 6, self.dot, self.mode, gap=8, margins=(16, 11, 20, 11))
        )

        self.note_text = label(wrap=True)
        self.note_go, self.note_other = button("", self._use_offer, "go", "sm"), button("", self._other, size="sm")
        self.note = frame(
            "note", column(self.note_text, row(self.note_go, self.note_other, None, gap=10), gap=10, margins=(16, 13, 16, 14))
        )
        self._offer: tuple[VoiceRef, VoiceRef] | None = None
        self.list = QVBoxLayout()
        self.list.setSpacing(0)
        page = Centred(860, (24, 20, 24, 40), 14)
        page.body.addWidget(self.note)
        page.body.addLayout(self.list)
        page.body.addStretch(1)
        self.scroll = scroller(page)

        self.count = label(kind="quiet")
        self.readings = QCheckBox(tr("Show how numbers are read"))
        self.readings.setChecked(self._ctx.settings.show_readings)
        self.readings.toggled.connect(self._readings)
        self.add = button(tr("Paragraph"), self.add_block, icon_name="plus")
        self.add.setToolTip(tr("Add a paragraph at the end"))
        self.add.setAccessibleName(self.add.toolTip())
        self.readings.setToolTip(tr("Show how numbers and short forms are read aloud"))
        self.go = button("", self.generate, "go")
        self.go.setToolTip("Ctrl+Enter")
        self.go.setMinimumWidth(170)
        foot = frame("footbar", row(self.count, None, self.readings, self.add, self.go, gap=14, margins=(24, 10, 20, 10)))
        self._narrow = False
        self.bar = QProgressBar(textVisible=False, maximum=100)
        self.bar.setObjectName("run")
        self.bar.setAccessibleName(tr("Generation progress"))
        self.doing, self.percent = label(kind="quiet"), label(kind="percent")
        self.run = frame("run", column(self.bar, row(self.doing, None, self.percent, margins=(24, 6, 22, 5)), gap=0))
        self.run.hide()
        self._run_over = QTimer(self, singleShot=True, interval=900)
        self._run_over.timeout.connect(self.run.hide)

        self.side = SidePanel(studio, player, self.choose_voice, open_settings, Helper(studio, self.show_text))
        self.setLayout(column(top, row(column(self.scroll, self.run, foot, gap=0), self.side, gap=0), gap=0))

        self._soon = QTimer(self, singleShot=True, interval=120)
        self._soon.timeout.connect(self._summary)
        studio.rebuilt.connect(self.sync)
        studio.block_changed.connect(self._block_changed)
        studio.settings_changed.connect(self._refresh_all)
        studio.busy_changed.connect(self._refresh_all)
        studio.progressed.connect(self._progress)
        player.ticked.connect(self._follow)
        player.changed.connect(lambda: self._follow(player.position))
        self.sync()

    def resizeEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().resizeEvent(e)
        if self._narrow != (narrow := self.width() - self.side.width() < 800):
            self._narrow = narrow
            self.readings.setText(tr("Readings") if narrow else tr("Show how numbers are read"))
            self.add.setText("" if narrow else tr("Paragraph"))
            self._summary()

    # drawing
    def sync(self) -> None:
        """Match the paragraph views to the script, keeping the ones that still exist."""
        s = self.studio.script
        self.title.setText(s.title)
        self.languages.select(s.language)
        self.mode.setCurrentIndex(self.mode.findData(self._ctx.settings.mode))
        wanted = [b.id for b in s.blocks]
        for gone in set(self.views) - set(wanted):
            v = self.views.pop(gone)
            self.list.removeWidget(v)
            v.hide()
            v.deleteLater()
        for n, b in enumerate(s.blocks):
            v = self.views.get(b.id)
            if v is None:
                v = self.views[b.id] = BlockView(self, b)
            if self.list.indexOf(v) != n:
                self.list.removeWidget(v)
                self.list.insertWidget(n, v)
            v.show_block()
        self._summary()

    def _refresh_all(self) -> None:
        self.mode.setCurrentIndex(self.mode.findData(self._ctx.settings.mode))
        for v in self.views.values():
            v.show_block()
        self._summary()

    def _block_changed(self, block_id: str) -> None:
        if v := self.views.get(block_id):
            v.show_block()
        self._soon.start()

    def _summary(self) -> None:
        st = self.studio
        full = [b for b in st.script.blocks if b.text.strip()]
        states = {b.id: st.status(b).kind for b in full}
        speed = st.script.values.get("speed", 1.0)
        seconds = 0.0
        for b in full:
            t = st.take(b)
            seconds += (t.duration if t and states[b.id] == "ready" else len(b.text) / 13 / speed) + b.pause_ms / 1000
        letters = count(sum(width(b.text) for b in full), tr("letter"))
        self.count.setText(letters if self._narrow else tr("{}, about {} of audio").format(letters, clock(seconds)))
        todo, blocked = [b for b in full if states[b.id] in ("none", "stale", "failed")], st.blocked()
        if st.bridge.busy:
            text = tr("Stop")
        elif blocked:
            text = tr("Voice not available")
        elif not full:
            text = tr("Generate speech")
        elif not todo:
            text = tr("Up to date")
        else:
            text = tr("Generate speech") if len(todo) == len(full) else tr("Generate {} changed").format(len(todo))
        self.go.setText(text)
        self.go.setEnabled(st.bridge.busy or (bool(todo) and not blocked))
        restyle(self.dot, kind="warn" if self._ctx.policy.down and self._ctx.settings.mode != "offline" else "ok")
        self._show_note(blocked)

    def _progress(self, block_id: str) -> None:
        if (v := self.views.get(block_id)) and (b := v.block):
            v.show_state(self.studio.status(b))
        p = self.studio.progress
        if p is None:  # stopped, or nothing could be made
            self._run_over.stop()
            self.run.hide()
            return
        total = len(p.letters)
        self.doing.setText(
            tr("Done") if p.stage == "done"
            else tr("Joining the paragraphs") if p.stage == "joining" and total > 1
            else tr("Finishing the audio") if p.stage == "joining"
            else self._trying(p) if p.again
            else tr("Generating, {} of {} paragraphs ready").format(p.ready, total) if total > 1
            else tr("Generating")
        )  # fmt: skip
        self.bar.setValue(p.percent)
        self.percent.setText(f"{p.percent}%")
        self.run.show()
        if p.stage == "done":
            self._run_over.start()
        else:
            self._run_over.stop()

    def _trying(self, p: Progress) -> str:
        """Why the percent stands still: the engine dropped out and is being asked again."""
        block, (attempt, most) = max(p.again.items(), key=lambda x: x[1])
        b = self.studio.script.find(block)
        name = self._ctx.engines[self.studio.script.voice_of(b).engine].name if b else tr("The engine")
        return tr("{} dropped the request. Trying again, {} of {}").format(name, attempt, most)

    def _show_note(self, blocked: tuple[VoiceRef, str] | None) -> None:
        self._offer = None
        reveal(self.note, blocked is not None and not self.studio.bridge.busy)
        if blocked is None:
            return
        ref, why = blocked
        book, policy = self._ctx.book, self._ctx.policy
        offer = policy.suggest(ref, self.studio.language) if self._ctx.settings.when_unreachable == "ask" else None
        text = tr("{} can’t speak right now. {}").format(book.name(ref), why)
        if offer:
            self._offer = (ref, offer.ref)
            a, b = book.facts(offer.ref).hz, book.facts(ref).hz
            near = (
                "" if not a or not b else tr(" (both {} Hz)").format(a) if a == b else tr(" ({} Hz, yours is {} Hz)").format(a, b)
            )
            text += " " + tr(
                "{} is the closest voice available{}, but it will sound like a different person. Finished paragraphs keep their audio."
            ).format(offer.name, near)
        self.note_text.setText(text)
        reveal(self.note_go, offer is not None)
        self.note_go.setText(tr("Use {}").format(offer.name) if offer else "")
        self.note_other.setText(tr("Try again") if ref.engine in policy.down else tr("Go back to Hybrid"))
        reveal(self.note_other, ref.engine in policy.down or self._ctx.settings.mode != "hybrid")

    def _follow(self, at: float) -> None:
        p = self._player
        seg = next((s for s in p.track.segments if s.start <= at <= s.end), None) if p.track and p.playing else None
        for v in self.views.values():
            mine = seg if seg and seg.block_id == v.id else None
            was = v.edit.live
            v.follow(mine, at)
            if v.edit.live and not was:
                self.scroll.ensureWidgetVisible(v, 0, 60)

    # actions
    def _language(self, key: str) -> None:
        if self.studio.bridge.busy:
            self.languages.select(self.studio.language)
            self.studio.said.emit(tr("Wait for generation to finish, or press Stop."))
            return
        self._player.pause()
        self.studio.switch(key)

    def _mode(self) -> None:
        self._ctx.set_mode(self.mode.currentData())
        self.studio.settings_changed.emit()

    def _readings(self, on: bool) -> None:
        self._ctx.settings.show_readings = on
        self._ctx.store.save()
        self._refresh_all()

    def _use_offer(self) -> None:
        if self._offer:
            self.studio.swap_voice(*self._offer)

    def _other(self) -> None:
        policy = self._ctx.policy
        blocked = self.studio.blocked()
        if blocked and blocked[0].engine in policy.down:
            policy.down.pop(blocked[0].engine)
            self.studio.settings_changed.emit()
            self.generate()
        else:
            self._ctx.set_mode("hybrid")
            self.studio.settings_changed.emit()

    def choose_voice(self, block_id: str = "") -> None:
        self.voice_wanted.emit(block_id)

    def generate(self) -> None:
        self._summary()  # the button may be a moment behind the last keystroke
        if self.studio.bridge.busy:
            self.studio.stop()
        elif self.go.isEnabled():
            self._start(self.studio.todo(), False)

    def new_take(self, block_id: str) -> None:
        b = self.studio.script.find(block_id)
        if b is None or not b.text.strip():
            return
        ref = self.studio.script.voice_of(b)
        if why := self._ctx.policy.reason(ref, self.studio.language):
            self.studio.said.emit(why)
            return
        self._start([b], True)

    def _start(self, blocks: list[Block], fresh: bool) -> None:
        if dialogs.may_send(self, self.studio, blocks):
            self._player.pause()
            self.studio.generate(blocks, fresh)

    def _focus(self, block_id: str, at: int = 0) -> None:
        if v := self.views.get(block_id):
            v.edit.setFocus()
            v.edit.place(at)
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(v, 0, 80) if block_id in self.views else None)

    def show_text(self, block_id: str, start: int, end: int) -> None:
        """Select a part of a paragraph and bring it into view."""
        self._focus(block_id)
        if v := self.views.get(block_id):
            v.edit.select(start, end)

    def split(self, block_id: str, texts: list[str]) -> None:
        added = self.studio.change(tr("new paragraph"), lambda s: s.split(block_id, texts), rebuild=True)
        self._focus(added[0].id)  # type: ignore[index]

    def paste(self, block_id: str, before: str, parts: list[str], after: str) -> None:
        texts = [before + parts[0], *parts[1:-1], parts[-1] + after]
        added = self.studio.change(tr("paste"), lambda s: s.split(block_id, texts), rebuild=True)
        self._focus(added[-1].id, len(parts[-1]))  # type: ignore[index]
        self.studio.said.emit(tr("Pasted as {} paragraphs.").format(len(parts)))

    def join(self, block_id: str) -> None:
        if self.studio.script.index(block_id):
            above, at = self.studio.change(tr("join"), lambda s: s.join_previous(block_id), rebuild=True)  # type: ignore[misc]
            self._focus(above.id, at)

    def add_block(self) -> None:
        def work(s) -> Block:  # type: ignore[no-untyped-def]
            s.blocks.append(Block(new_id(), pause_ms=s.blocks[-1].pause_ms))
            return s.blocks[-1]

        self._focus(self.studio.change(tr("new paragraph"), work, rebuild=True).id)  # type: ignore[attr-defined]

    def delete_block(self, block_id: str) -> None:
        self.studio.change(tr("delete"), lambda s: s.remove(block_id), rebuild=True)
        self.studio.rebuild_track()
        self.window().toast.say(tr("Paragraph deleted."), tr("Undo"), self.studio.doc.undo.undo)  # type: ignore[attr-defined]

    def move_block(self, block_id: str, step: int) -> None:
        i = self.studio.script.index(block_id)
        if 0 <= i + step < len(self.studio.script.blocks):
            self.studio.change(tr("move"), lambda s: s.move(block_id, step), rebuild=True)
            self.studio.rebuild_track()
            self._focus(block_id)

    def seek_word(self, block_id: str, word: int) -> None:
        track = self._player.track
        seg = next((s for s in track.segments if s.block_id == block_id), None) if track else None
        if seg and word < len(seg.words):
            self._player.seek(seg.words[word].start)

    def focused_block(self) -> str:
        return next((k for k, v in self.views.items() if v.edit.hasFocus()), "")

    def _fill_menu(self) -> None:
        m, st = self._menu, self.studio
        m.clear()
        m.addAction(tr("New script"), lambda: st.open(self._ctx.new_script(st.language)))
        m.addSeparator()
        st.save()
        for script_id, title, _, _ in self._ctx.scripts.recent(st.language, 15):
            a = m.addAction(title or tr("Untitled"), lambda i=script_id: self._open(i))
            a.setEnabled(script_id != st.script.id)
        if st.bridge.busy:
            for a in m.actions():
                a.setEnabled(False)

    def _open(self, script_id: str) -> None:
        if s := self._ctx.scripts.load(script_id):
            self.studio.open(s)
