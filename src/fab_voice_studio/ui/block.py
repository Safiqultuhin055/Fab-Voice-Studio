"""One paragraph: the text editor, how its numbers are read, its status and its takes."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QMimeData, QPointF, Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence, QPainter, QPen, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QFrame, QGridLayout, QMenu, QSizePolicy, QTextEdit, QWidget

from ..domain.documents import MAX_PAUSE_MS, Block, Segment
from ..domain.models import Token
from ..i18n import tr
from ..text.normalizer import tokenize
from ..text.sentences import paragraphs
from .theme import font, theme
from .widgets import VoicePicture, column, label, restyle, reveal, row, rule, tool

if TYPE_CHECKING:
    from .session import Status
    from .studio_page import StudioPage


class ScriptEdit(QTextEdit):
    """Grows with its text. While its audio plays it shows the spoken word instead of a caret."""

    typed = Signal(str)
    split_at = Signal(str, str)
    joined = Signal()
    pasted = Signal(str, list, str)
    seek_word = Signal(int)
    undone = Signal(bool)

    def __init__(self, language: str) -> None:
        super().__init__()
        self.setObjectName("script")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAcceptRichText(False)
        self.setUndoRedoEnabled(False)  # undo belongs to the whole script, not one box
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFont(font(21))
        self.document().setDocumentMargin(1)
        self.setPlaceholderText(tr("Write or paste your script here") if language == "en" else "এখানে লিখুন বা পেস্ট করুন")
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self.textChanged.connect(lambda: self.typed.emit(self.toPlainText()))
        self._tokens: list[Token] = []
        self._now: list[int] = []
        self.live = False

    def load(self, text: str) -> None:
        if text == self.toPlainText() and self.document().firstBlock().blockFormat().lineHeight():
            return
        at = self.textCursor().position()
        self.blockSignals(True)
        self.setPlainText(text)
        c = QTextCursor(self.document())
        c.select(QTextCursor.SelectionType.Document)
        f = QTextBlockFormat()
        f.setLineHeight(120, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        c.mergeBlockFormat(f)
        self.blockSignals(False)
        self.place(min(at, self.document().characterCount() - 1))
        self._fit()

    def place(self, at: int) -> None:
        c = self.textCursor()
        c.setPosition(at)
        self.setTextCursor(c)

    def select(self, start: int, end: int) -> None:
        c = self.textCursor()
        c.setPosition(self._units(start))
        c.setPosition(self._units(end), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def _fit(self, *_: object) -> None:
        self.setFixedHeight(math.ceil(self.document().size().height()) + 6)

    def resizeEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().resizeEvent(e)
        self._fit()

    def wheelEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        e.ignore()

    def _halves(self) -> tuple[str, str]:
        c, text = self.textCursor(), self.document()
        a, b = QTextCursor(text), QTextCursor(text)
        a.setPosition(c.selectionStart(), QTextCursor.MoveMode.KeepAnchor)
        b.setPosition(c.selectionEnd())
        b.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        return tuple(x.selectedText().replace("\u2029", "\n").replace("\u2028", "\n") for x in (a, b))  # type: ignore[return-value]

    def keyPressEvent(self, e: QKeyEvent) -> None:
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
        if e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo):
            self.undone.emit(e.matches(QKeySequence.StandardKey.Undo))  # Qt gives this key to the text box, never to the window
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not shift and not ctrl:
            a, b = self._halves()
            self.split_at.emit(a.rstrip(), b.lstrip())
        elif (e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ctrl) or (self.live and e.key() == Qt.Key.Key_Space):
            e.ignore()  # the window generates, or pauses
        elif e.key() == Qt.Key.Key_Backspace and not self.textCursor().hasSelection() and self.textCursor().position() == 0:
            self.joined.emit()
        else:
            super().keyPressEvent(e)

    def insertFromMimeData(self, data: QMimeData) -> None:
        text = data.text().replace("\r\n", "\n")
        parts = paragraphs(text)
        if len(parts) > 1:
            a, b = self._halves()
            self.pasted.emit(a, parts, b)
        else:
            self.insertPlainText(text.strip("\n"))

    # playback view
    def show_live(self, now: list[int], done: int) -> None:
        """now: words being spoken. done: how many words are already behind."""
        if not self.live:
            self.live = True
            self._tokens = tokenize(self.toPlainText(), "")
            self.setReadOnly(True)
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self._now = [i for i in now if i < len(self._tokens)]
        marks = []
        if self._tokens:
            rest = self._tokens[min(done, len(self._tokens) - 1)].start if done < len(self._tokens) else len(self.toPlainText())
            marks.append(self._mark(rest, len(self.toPlainText()), "mute"))
            marks += [self._mark(self._tokens[i].start, self._tokens[i].end, "hot") for i in self._now]
        self.setExtraSelections(marks)
        self.viewport().update()

    def end_live(self) -> None:
        if self.live:
            self.live, self._now = False, []
            self.setReadOnly(False)
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
            self.setExtraSelections([])

    def _units(self, at: int) -> int:
        """Python counts characters, Qt counts UTF-16 units. They differ after an emoji."""
        return len(self.toPlainText()[:at].encode("utf-16-le")) // 2

    def _mark(self, start: int, end: int, colour: str) -> QTextEdit.ExtraSelection:
        s = QTextEdit.ExtraSelection()
        s.cursor = QTextCursor(self.document())  # type: ignore[attr-defined]
        s.cursor.setPosition(self._units(start))  # type: ignore[attr-defined]
        s.cursor.setPosition(self._units(end), QTextCursor.MoveMode.KeepAnchor)  # type: ignore[attr-defined]
        f = QTextCharFormat()
        f.setForeground(theme.colour(colour))
        s.format = f  # type: ignore[attr-defined]
        return s

    def paintEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().paintEvent(e)
        if not self._now:
            return
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(theme.colour("hot"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i in self._now:
            c = QTextCursor(self.document())
            c.setPosition(self._units(self._tokens[i].start))
            a = self.cursorRect(c)
            c.setPosition(self._units(self._tokens[i].end))
            b = self.cursorRect(c)
            if a.top() == b.top():
                y = a.top() + 3.5
                p.drawLine(QPointF(a.left() + 2, y), QPointF(b.left() - 1, y))

    def mousePressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if not self.live:
            super().mousePressEvent(e)
            return
        at = self.cursorForPosition(e.position().toPoint()).position()
        hit = next((i for i, t in enumerate(self._tokens) if self._units(t.start) <= at <= self._units(t.end)), None)
        if hit is not None:
            self.seek_word.emit(hit)


class BlockView(QWidget):
    def __init__(self, page: StudioPage, block: Block) -> None:
        super().__init__()
        self.id = block.id
        self._page, self._studio = page, page.studio
        self.picture = VoicePicture(clickable=True)
        self.picture.clicked.connect(lambda: page.choose_voice(self.id))
        self.edit = ScriptEdit(self._studio.language)
        self.edit.typed.connect(lambda text: self._studio.set_text(self.id, text))
        self.edit.split_at.connect(lambda a, b: page.split(self.id, [a, b]))
        self.edit.joined.connect(lambda: page.join(self.id))
        self.edit.pasted.connect(lambda a, parts, b: page.paste(self.id, a, parts, b))
        self.edit.undone.connect(lambda back: self._studio.doc.undo.undo() if back else self._studio.doc.undo.redo())
        self.edit.seek_word.connect(lambda i: page.seek_word(self.id, i))
        self.reads = label(kind="quiet", wrap=True)
        self.voice, self.state = label(kind="quiet"), label(kind="quiet")
        self.earlier = tool("left", tr("Earlier take"), lambda: self._studio.pick_take(self.id, -1), "sm")
        self.which = label(kind="quiet")
        self.later = tool("right", tr("Later take"), lambda: self._studio.pick_take(self.id, 1), "sm")
        self.again = tool("again", tr("New take of this paragraph"), lambda: page.new_take(self.id))
        self.more = tool("more", tr("More"))
        self.more.setPopupMode(self.more.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.more)
        menu.addAction(tr("Move up"), lambda: page.move_block(self.id, -1)).setShortcut("Alt+Up")
        menu.addAction(tr("Move down"), lambda: page.move_block(self.id, 1)).setShortcut("Alt+Down")
        menu.addAction(tr("Use the script’s voice"), lambda: self._studio.set_voice(self._studio.script.voice, self.id))
        self.more.setMenu(menu)
        self.bin = tool("bin", tr("Delete paragraph"), lambda: page.delete_block(self.id))
        meta = row(self.voice, self.state, self.earlier, self.which, self.later, None, self.again, self.more, self.bin, gap=6)
        self.shorter = tool("minus", tr("Shorter pause"), lambda: self._pause(-100), "sm")
        self.gap = label(kind="quiet")
        self.longer = tool("plus", tr("Longer pause"), lambda: self._pause(100), "sm")
        self.gap.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.between = QWidget()
        line = rule()
        self.between.setLayout(row(self.shorter, self.gap, self.longer, 8, line, gap=2, margins=(0, 0, 0, 10)))
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.addWidget(self.picture, 0, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(column(self.edit, self.reads, meta, self.between, gap=2), 0, 1)
        self.show_block()

    @property
    def block(self) -> Block | None:
        return self._studio.script.find(self.id)

    def _pause(self, step: int) -> None:
        if b := self.block:
            self._studio.set_pause(self.id, max(0, min(MAX_PAUSE_MS, b.pause_ms + step)))

    def show_block(self) -> None:
        b, s = self.block, self._studio
        if b is None:
            return
        self.edit.load(b.text)
        self.edit.setAccessibleName(tr("Paragraph {}").format(s.script.index(b.id) + 1))
        ref = s.script.voice_of(b)
        status, take = s.status(b), s.take(b)
        shown = take.voice if take and status.kind == "ready" else ref
        self.picture.show_facts(s.ctx.book.facts(shown))
        self.picture.fade = 0.55 if status.kind == "making" else 1.0
        self.picture.setToolTip(tr("{}. Click to change the voice of this paragraph").format(s.ctx.book.name(ref)))
        self.picture.setAccessibleName(self.picture.toolTip())
        self.voice.setText(s.ctx.book.name(shown))
        self.show_state(status)
        takes = s.doc.takes.get(b.id, [])
        n = next((i for i, t in enumerate(takes) if t.id == b.take_id), 0)
        for w in (self.earlier, self.which, self.later):
            reveal(w, len(takes) > 1)
        self.which.setText(tr("Take {} of {}").format(n + 1, len(takes)))
        self.earlier.setEnabled(n > 0)
        self.later.setEnabled(n < len(takes) - 1)
        self.gap.setText(tr("{} s pause").format(f"{b.pause_ms / 1000:.1f}"))
        reveal(self.between, s.script.blocks[-1].id != b.id)
        self.again.setEnabled(not s.bridge.busy)
        self._show_reads(b)

    def show_state(self, status: Status) -> None:
        self.state.setText(status.text)
        restyle(self.state, kind={"ready": "ok", "stale": "warn", "failed": "warn"}.get(status.kind, "quiet"))

    def _show_reads(self, b: Block) -> None:
        s = self._studio
        tags = s.capabilities(s.script.voice_of(b).engine).delivery_tags
        found = (
            [t for t in tokenize(b.text, s.language, s.lexicon, tags) if t.rule and t.written != t.spoken]
            if s.ctx.settings.show_readings
            else []
        )
        said, quiet = [t for t in found if t.spoken], [t.written for t in found if t.rule == "tag"]
        parts = [f"{t.written.rstrip('।,;.')} → {t.spoken.rstrip('।,;.')}" for t in said[:12]]
        if len(said) > 12:
            parts.append(tr("and {} more").format(len(said) - 12))
        if quiet:
            parts.append(tr("{} is skipped: this engine has no delivery tags").format(", ".join(quiet)))
        self.reads.setText("     ".join(parts))
        reveal(self.reads, bool(parts))

    def follow(self, segment: Segment | None, at: float) -> None:
        """Light up what is being spoken, as finely as the engine's timing allows."""
        b = self.block
        if segment is None or b is None or b.text.strip() != segment.text:
            self.edit.end_live()
            return
        words = segment.words
        if not words:
            self.edit.show_live([], 10**9)
            return
        i = max((n for n, w in enumerate(words) if at >= w.start), default=-1)
        now = (
            [n for n, w in enumerate(words) if i >= 0 and w == words[i]] if segment.kind == "sentence" else [i] if i >= 0 else []
        )
        done = (now[-1] if now else i) + 1
        if now != self.edit._now or not self.edit.live:
            self.edit.show_live(now, done)
