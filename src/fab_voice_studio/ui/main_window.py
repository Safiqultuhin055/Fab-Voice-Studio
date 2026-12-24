"""The window: rail, pages, player."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QWidget,
)

from .. import __version__
from ..audio.process import Track
from ..context import Context
from ..domain.models import Voice, VoiceRef
from ..i18n import tr
from ..storage.repositories import Render
from . import bridge
from .dialogs import ExportDialog, Picker
from .library_page import LibraryPage
from .player import Dock, Player
from .session import Studio
from .settings_page import SettingsPage
from .studio_page import StudioPage
from .theme import pixmap, theme
from .voices_page import VoiceList, VoicesPage
from .widgets import Toast, column, frame, label, row, scroller
from .words_page import WordsPage

PAGES = [("studio", "Studio"), ("voices", "Voices"), ("library", "Library"), ("words", "Pronunciation"), ("settings", "Settings")]
MARK = [(9, 22), (15, 31), (21, 24), (27, 34), (33, 18)]


def mark(size: int, tile: bool = False) -> QPixmap:
    """The logo: sound hanging from a matra."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 40, size / 40)
    if tile:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1B3FE0"))
        p.drawRoundedRect(0, 0, 40, 40, 9, 9)
        p.translate(5, 4.5)
        p.scale(0.75, 0.75)
    p.setPen(QPen(QColor("#FFFFFF"), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(4, 9), QPointF(36, 9))
    for x, y in MARK:
        p.drawLine(QPointF(x, 9), QPointF(x, y))
    p.end()
    return pm


def app_icon() -> QIcon:
    i = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        i.addPixmap(mark(s, tile=True))
    return i


class Rail(QWidget):
    def __init__(self, go) -> None:  # type: ignore[no-untyped-def]
        super().__init__()
        self.setFixedWidth(212)
        logo = label()
        pm = mark(76)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        name = label("Fab Voice\nStudio")
        name.setObjectName("brand")
        version = label(f"{tr('Version')} {__version__}\nDBL Digital")
        version.setObjectName("version")
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        links = column(gap=4)
        for key, text in PAGES:
            b = QPushButton(f"  {tr(text)}")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            i = QIcon(pixmap(key, "#FFFFFF"))
            i.addPixmap(pixmap(key, "#1B3FE0"), QIcon.Mode.Normal, QIcon.State.On)
            b.setIcon(i)
            b.clicked.connect(lambda _=False, k=key: go(k))
            self._group.addButton(b)
            self.buttons[key] = b
            links.addWidget(b)
        self.setLayout(
            row(
                frame(
                    "rail",
                    column(
                        row(logo, name, None, gap=10, margins=(8, 0, 0, 0)),
                        14,
                        links,
                        None,
                        row(version, margins=(12, 0, 0, 0)),
                        gap=0,
                        margins=(12, 20, 12, 16),
                    ),
                )
            )
        )


class MainWindow(QMainWindow):
    def __init__(self, ctx: Context) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("Fab Voice Studio")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(1100, 680)
        self.resize(1360, 860)
        self.studio, self.player = Studio(ctx), Player(ctx)
        self.rail = Rail(self.go)
        self.pages: dict[str, QWidget] = {
            "studio": StudioPage(self.studio, self.player, lambda: self.go("settings")),
            "voices": VoicesPage(self.studio, self.player, self._use),
            "library": LibraryPage(ctx, self.player, self.say, self._reuse, self.export),
            "words": WordsPage(self.studio),
            "settings": SettingsPage(self.studio, self.say, self._voices_changed),
        }
        self.stack = QStackedWidget()
        for p in self.pages.values():
            self.stack.addWidget(p)
        self.dock = Dock(self.player, lambda: self.export(self.player.track))
        right = column(self.stack, self.dock, gap=0)
        right.setStretch(0, 1)
        centre = QWidget()
        centre.setLayout(row(self.rail, right, gap=0))
        self.setCentralWidget(centre)
        self.toast = Toast(centre)
        self.studio.said.connect(self.say)
        self.player.problem.connect(self.say)
        self.studio.track_changed.connect(self._track)
        self.studio_page.voice_wanted.connect(self.pick_voice)
        for keys, work in {
            "Ctrl+Return": self._generate, "Ctrl+Enter": self._generate, "Ctrl+K": lambda: self.pick_voice(""), "Ctrl+E": lambda: self.export(self.player.track), "Ctrl+S": self._save,
            "Alt+Up": lambda: self._move(-1), "Alt+Down": lambda: self._move(1),
        }.items():  # fmt: skip
            QShortcut(QKeySequence(keys), self, activated=work)
        for standard, work in (
            (QKeySequence.StandardKey.Undo, lambda: self._undo("undo")),
            (QKeySequence.StandardKey.Redo, lambda: self._undo("redo")),
        ):
            QShortcut(QKeySequence(standard), self, activated=work)
        if ctx.settings.window:
            self.restoreGeometry(QByteArray.fromBase64(ctx.settings.window.encode()))
        theme.changed.connect(self.update)
        self.go("studio")
        self.studio.rebuild_track()

    def begin(self) -> None:
        """Work that can wait until the window is on screen."""
        QTimer.singleShot(0, lambda: bridge.run(self, lambda _: self.ctx.tidy()))
        if self.ctx.gate.is_open() and "edge" in self.ctx.settings.told_about:
            bridge.run(self, lambda _: self.ctx.book.refresh("edge"), lambda _: self._voices_changed(), lambda _: None)

    @property
    def studio_page(self) -> StudioPage:
        return self.pages["studio"]  # type: ignore[return-value]

    def say(self, text: str, *more: object) -> None:
        if text:
            self.toast.say(text, *more)  # type: ignore[arg-type]

    def go(self, key: str) -> None:
        old = self.stack.currentWidget()
        if isinstance(old, WordsPage):
            old.save()
        if key != "voices":
            self.player.stop_preview()
        page = self.pages[key]
        if hasattr(page, "refresh"):
            page.refresh()
        self.stack.setCurrentWidget(page)
        self.rail.buttons[key].setChecked(True)

    def _voices_changed(self) -> None:
        self.studio.settings_changed.emit()
        if self.stack.currentWidget() is self.pages["voices"]:
            self.pages["voices"].refresh()  # type: ignore[attr-defined]

    def _track(self, track: Track | None, play: bool) -> None:
        self.player.load(track, keep_position=not play)
        if play:
            self.player.play()

    def _generate(self) -> None:
        if self.stack.currentWidget() is self.studio_page:
            self.studio_page.generate()

    def _save(self) -> None:
        self.studio.save()
        self.say(tr("Saved. Changes are also saved as you type."))

    def _undo(self, which: str) -> None:
        box = QApplication.focusWidget()
        if isinstance(box, (QLineEdit, QPlainTextEdit)):
            getattr(box, which)()
        elif self.stack.currentWidget() is self.studio_page:
            getattr(self.studio.doc.undo, which)()

    def _move(self, step: int) -> None:
        if block_id := self.studio_page.focused_block():
            self.studio_page.move_block(block_id, step)

    def export(self, track: Track | None) -> None:
        if track:
            self.player.pause()
            ExportDialog(self, self.ctx, track, self.say).exec()

    def _reuse(self, r: Render) -> None:
        if self.studio.bridge.busy:
            self.say(tr("Wait for generation to finish, or press Stop."))
            return
        self.studio.reuse(r)
        self.go("studio")

    def _use(self, voice: Voice) -> None:
        """From the Voices page: becomes the script's voice, in the script of its language."""
        if self.studio.bridge.busy:
            self.say(tr("Wait for generation to finish, or press Stop."))
            return
        self.studio.switch(voice.language)
        self.studio.set_voice(voice.ref)
        self.go("studio")

    def pick_voice(self, block_id: str = "") -> None:
        s = self.studio
        if self.stack.currentWidget() is not self.studio_page:
            self.go("studio")
        self.player.pause()

        def current() -> VoiceRef:
            b = s.script.find(block_id) if block_id else None
            return s.script.voice_of(b) if b else s.script.voice

        def choose(v: Voice) -> None:
            s.set_voice(v.ref, block_id)
            d.accept()

        voices = VoiceList(s, self.player, choose, current)
        title = (
            tr("Voice for paragraph {}").format(s.script.index(block_id) + 1) if block_id else tr("Voice for the whole script")
        )
        holder = QWidget()
        holder.setObjectName("plain")
        holder.setLayout(column(voices, None, margins=(0, 0, 8, 0)))
        d = Picker(self, scroller(holder), title)
        QTimer.singleShot(0, voices.search.setFocus)
        d.exec()
        self.player.stop_preview()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        """Keys nobody else wanted. Text boxes and buttons keep Space for themselves."""
        if e.key() == Qt.Key.Key_Space and not e.modifiers() and self.player.track:
            self.player.toggle()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        words = self.pages["words"]
        assert isinstance(words, WordsPage)
        words.save()
        self.toast._expire()
        self.ctx.settings.window = bytes(self.saveGeometry().toBase64().data()).decode()
        self.player.close()
        self.studio.close()
        bridge.wait_all()
        self.ctx.close()
        e.accept()
