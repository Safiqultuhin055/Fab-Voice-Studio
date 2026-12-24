"""Voice picker, export, and the questions asked before sending text to a paid or online engine."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QPlainTextEdit, QRadioButton, QWidget

from ..audio import subtitles
from ..audio.process import Track
from ..context import Context
from ..domain.documents import Block
from ..i18n import clock, count, tr
from ..services.export import export, safe_name
from . import bridge
from .session import Studio
from .widgets import button, column, label, row

OWNERS = {"edge": "Microsoft", "azure": "Microsoft Azure", "elevenlabs": "ElevenLabs", "gemini": "Google"}
FORMATS = {
    "mp3": ("MP3", "For sharing and upload"),
    "wav": ("WAV", "16-bit, for editing"),
    "srt": ("SRT", "Subtitles for YouTube and editors"),
    "vtt": ("VTT", "Subtitles for web video"),
}


def ask(parent: QWidget, title: str, text: str, yes: str, no: str = "") -> bool:
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.setMinimumWidth(460)
    body = label(text)
    body.setWordWrap(True)
    go, back = button(yes, d.accept, "go"), button(no or tr("Cancel"), d.reject)
    d.setLayout(column(label(title, "h2"), body, 6, row(None, back, go), gap=10, margins=(22, 20, 22, 20)))
    go.setDefault(True)
    return d.exec() == QDialog.DialogCode.Accepted


def may_contact(parent: QWidget, ctx: Context, engine: str) -> bool:
    """Say once per online engine where the text goes."""
    e = ctx.engines[engine]
    if not e.capabilities(None).needs_network or engine in ctx.settings.told_about:
        return True
    text = tr("{} works online. The text you generate is sent to {}. Offline voices keep everything on this PC.").format(
        e.name, OWNERS.get(engine, e.name)
    )
    if engine == "gemini":
        text += "\n\n" + tr(
            "With a free key, Google may use the text and audio, and people may read them. Keep private scripts out."
        )
    if not ask(parent, tr("Your script leaves this PC"), text, tr("Continue")):
        return False
    ctx.settings.told_about.append(engine)
    ctx.store.save()
    return True


def may_send(parent: QWidget, studio: Studio, blocks: list[Block]) -> bool:
    ctx, script = studio.ctx, studio.script
    engines = dict.fromkeys(script.voice_of(b).engine for b in blocks)
    if not all(may_contact(parent, ctx, e) for e in engines):
        return False
    paid = [b for b in blocks if studio.capabilities(script.voice_of(b).engine).paid]
    chars = sum(len(ctx.generator.job(script, b, studio.lexicon).spoken) for b in paid)
    if chars <= ctx.settings.confirm_chars:
        return True
    names = ", ".join(ctx.engines[e].name for e in engines if studio.capabilities(e).paid)
    return ask(
        parent,
        tr("Use {}?").format(count(chars, tr("character"))),
        tr("{} charges by the character. This run sends {}.").format(names, count(chars, tr("character"))),
        tr("Generate"),
    )


class Picker(QDialog):
    """The voice list, opened over Studio."""

    def __init__(self, parent: QWidget, page: QWidget, title: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 640)
        self.setLayout(column(label(title, "h2"), page, gap=12, margins=(22, 18, 14, 14)))


class ExportDialog(QDialog):
    def __init__(self, parent: QWidget, ctx: Context, track: Track, said: Callable[..., None]) -> None:
        super().__init__(parent)
        self._ctx, self._track, self._said = ctx, track, said
        s = ctx.settings
        self.setWindowTitle(tr("Export"))
        self.setMinimumWidth(560)
        self.formats: dict[str, QRadioButton] = {}
        cards = []
        for key, (name, note) in FORMATS.items():
            r = QRadioButton(name)
            r.setChecked(key == s.export_format)
            r.toggled.connect(lambda on: on and self._show())
            self.formats[key] = r
            cards.append(column(r, label(tr(note), "quiet"), gap=0))
        grid = column(row(cards[0], cards[1], gap=20), row(cards[2], cards[3], gap=20), gap=10)
        for i in range(2):
            line = grid.itemAt(i * 1).layout()
            line.setStretch(0, 1)  # type: ignore[union-attr]
            line.setStretch(1, 1)  # type: ignore[union-attr]
        self.quality = QComboBox()
        self.each = QCheckBox(tr("One file per paragraph"))
        self.each.toggled.connect(lambda _: self._show())
        self.folder = label(kind="quiet", wrap=True, select=True)
        self.info = label(kind="quiet", wrap=True)
        self.preview = QPlainTextEdit(readOnly=True)
        self.preview.setStyleSheet("min-height: 170px; max-height: 170px;")
        self.go = button("", self._save, "go")
        folder = row(self.folder, button(tr("Change folder"), self._pick, size="sm"), gap=10)
        folder.setStretch(0, 1)
        self.setLayout(
            column(
                label(tr("Export"), "h2"),
                grid,
                self.quality,
                self.each,
                self.preview,
                self.info,
                folder,
                4,
                row(None, button(tr("Cancel"), self.reject), self.go),
                gap=12,
                margins=(22, 18, 22, 18),
            )
        )
        self._show()

    @property
    def kind(self) -> str:
        return next(k for k, r in self.formats.items() if r.isChecked())

    def _show(self) -> None:
        kind, s, t = self.kind, self._ctx.settings, self._track
        self.quality.clear()
        options = {
            "mp3": [(tr("128 kbps, small"), 128), (tr("192 kbps, good for most uses"), 192), (tr("320 kbps, largest"), 320)],
            "wav": [("44.1 kHz", 44100), ("48 kHz", 48000)],
        }.get(kind, [])
        for name, value in options:
            self.quality.addItem(name, value)
        self.quality.setCurrentIndex(max(0, self.quality.findData(s.mp3_kbps if kind == "mp3" else s.wav_rate)))
        self.quality.setVisible(bool(options))
        self.preview.setVisible(not options)
        if not options:
            found = subtitles.cues(t.segments, t.language)
            self.preview.setPlainText(subtitles.srt(found) if kind == "srt" else subtitles.vtt(found))
        lines = [f"{safe_name(t.title)}{' 01' if self.each.isChecked() else ''}.{kind}, {clock(t.duration)}"]
        if options and t.sources:
            lines.append(
                tr("The engine sent {}. Exporting at a higher setting does not add quality.").format("; ".join(t.sources))
            )
        if not options and any(x.kind == "none" for x in t.segments):
            lines.append(tr("One voice sent no word timings, so its paragraphs are one caption each."))
        if t.missing:
            lines.append(tr("{} without current audio will be left out.").format(count(t.missing, tr("paragraph"))))
        self.info.setText("\n".join(lines))
        self.folder.setText(str(self._ctx.output_dir()))
        self.go.setText(tr("Save {}").format(FORMATS[kind][0]))
        QTimer.singleShot(0, self, self.adjustSize)

    def _pick(self) -> None:
        found = QFileDialog.getExistingDirectory(self, tr("Choose a folder"), str(self._ctx.output_dir()))
        if found:
            self._ctx.settings.output_dir = found
            self._show()

    def _save(self) -> None:
        kind, s = self.kind, self._ctx.settings
        s.export_format = kind
        if kind == "mp3":
            s.mp3_kbps = self.quality.currentData()
        elif kind == "wav":
            s.wav_rate = self.quality.currentData()
        self._ctx.store.save()
        self.go.setEnabled(False)
        self.go.setText(tr("Saving…"))
        folder, each = self._ctx.output_dir(), self.each.isChecked()

        def done(paths: list[Path]) -> None:
            text = (
                tr("Saved {}").format(paths[0].name) if len(paths) == 1 else tr("Saved {}").format(count(len(paths), tr("file")))
            )
            self._said(text, tr("Open folder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
            self.accept()

        def failed(message: str) -> None:
            self._said(message)
            self.go.setEnabled(True)
            self._show()

        bridge.run(
            self,
            lambda _: export(self._track, folder, kind, kbps=s.mp3_kbps, wav_rate=s.wav_rate, per_paragraph=each),
            done,
            failed,
        )

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.go.isEnabled():
            self._save()
        else:
            super().keyPressEvent(e)
