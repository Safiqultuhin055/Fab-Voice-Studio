"""Pronunciation: how written words become spoken ones."""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QLineEdit, QPlainTextEdit, QWidget

from ..domain.models import StudioError
from ..i18n import count, tr
from ..text import lexicon
from ..text.normalizer import tokenize
from .session import Studio
from .theme import theme
from .widgets import Centred, Segmented, button, clear, column, label, row, scroller, tool

SAMPLE = {"bn": "মো. রহমান ১৬/১২/১৯৭১ তারিখে জন্ম নেন। টিকিটের দাম ৳১,২৫০, ছাড় ১৫%।", "en": "Dr. Rahman was born on 16 December 1971."}


class WordsPage(QWidget):
    def __init__(self, studio: Studio) -> None:
        super().__init__()
        self.setObjectName("page")
        self._studio, self._ctx = studio, studio.ctx
        self._language = studio.language
        self._rows: list[tuple[QLineEdit, QLineEdit]] = []
        self.tabs = Segmented([("bn", "বাংলা"), ("en", "English")], self._language)
        self.tabs.setFixedWidth(190)
        self.tabs.picked.connect(self._switch)
        self.test = QPlainTextEdit(SAMPLE[self._language])
        self.test.setFixedHeight(120)
        self.test.setAccessibleName(tr("Text to test"))
        self.test.textChanged.connect(self._hear)
        self.heard = label(wrap=True, select=True)
        self.heard.setTextFormat(Qt.TextFormat.RichText)
        self.note = label(kind="quiet", wrap=True)
        self.words = column(gap=8)
        self._save = QTimer(self, singleShot=True, interval=500)
        self._save.timeout.connect(self.save)
        left = column(
            label(tr("Try a line"), "h2"),
            self.test,
            label(tr("What the voice is given"), "h2"),
            self.heard,
            self.note,
            None,
            gap=12,
        )
        tools = row(
            button(tr("Add a word"), lambda: self._add("", "", True), icon_name="plus"),
            button(tr("Import"), self._import),
            button(tr("Export"), self._export),
            None,
        )
        right = column(
            label(tr("Your words"), "h2"),
            label(tr("Matched as whole words, before any engine sees the script."), "quiet", wrap=True),
            self.words,
            tools,
            None,
            gap=12,
        )
        both = row(left, right, gap=40)
        both.setStretch(0, 1)
        both.setStretch(1, 1)
        page = Centred(1160)
        page.body.addLayout(row(label(tr("Pronunciation"), "h1"), None, self.tabs))
        page.body.addWidget(
            label(
                tr("Voices stumble on digits, short forms and brand names. Studio rewrites them into words first."),
                "quiet",
                wrap=True,
            )
        )
        page.body.addLayout(both)
        page.body.addStretch(1)
        self.setLayout(column(scroller(page)))
        theme.changed.connect(self._hear)
        self._load()

    def refresh(self) -> None:
        self._load()

    def _load(self) -> None:
        clear(self.words)
        self._rows = []
        for lang, a, b in self._ctx.shelf.lexicon():
            if lang == self._language:
                self._add(a, b)
        self._hear()

    def _switch(self, language: str) -> None:
        self.save()
        fresh = self.test.toPlainText() == SAMPLE[self._language]
        self._language = language
        if fresh:
            self.test.setPlainText(SAMPLE[language])
        self._load()

    def _add(self, written: str, spoken: str, focus: bool = False) -> None:
        a, b = QLineEdit(written), QLineEdit(spoken)
        a.setPlaceholderText(tr("Written"))
        b.setPlaceholderText(tr("Spoken"))
        pair = (a, b)
        holder = QWidget()
        inner = row(a, b, tool("x", tr("Remove word"), lambda: self._remove(pair, holder)), gap=8)
        inner.setStretch(0, 1)
        inner.setStretch(1, 1)
        holder.setLayout(inner)
        for w in pair:
            w.textEdited.connect(lambda _: self._changed())
        self._rows.append(pair)
        self.words.addWidget(holder)
        if focus:
            a.setFocus()

    def _remove(self, pair: tuple[QLineEdit, QLineEdit], holder: QWidget) -> None:
        self._rows.remove(pair)
        holder.hide()
        holder.deleteLater()
        self._changed()

    def _changed(self) -> None:
        self._save.start()
        self._hear()

    def _mine(self) -> list[lexicon.Entry]:
        return [
            (self._language, a.text().strip(), b.text().strip()) for a, b in self._rows if a.text().strip() and b.text().strip()
        ]

    def save(self) -> None:
        self._save.stop()
        others = [e for e in self._ctx.shelf.lexicon() if e[0] != self._language]
        before = self._ctx.shelf.lexicon()
        after = others + self._mine()
        if sorted(before) != sorted(after):
            self._ctx.shelf.set_lexicon(after)
            self._ctx.reload_lexicon()
            self._studio.settings_changed.emit()

    def _hear(self) -> None:
        c = theme.colours
        tokens = tokenize(self.test.toPlainText(), self._language, {a: b for _, a, b in self._mine()})
        parts = [
            f'<span style="background-color:{c["tint"]};color:{c["brandink"]}">&nbsp;{html.escape(t.spoken)}&nbsp;</span>'
            if t.rule
            else html.escape(t.spoken)
            for t in tokens
            if t.spoken
        ]
        self.heard.setText(f'<p style="font-size:20px;line-height:150%">{" ".join(parts)}</p>')
        changed = sum(1 for t in tokens if t.rule and t.spoken)
        self.note.setText(
            tr("{} rewritten.").format(count(changed, tr("word")))
            if changed
            else tr("English engines read numbers themselves, so only your own words are changed here.")
            if self._language == "en"
            else tr("Nothing to rewrite.")
        )

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Import words"), "", "CSV (*.csv)")
        if not path:
            return
        try:
            new = lexicon.from_csv(Path(path).read_text("utf-8-sig"))
        except (StudioError, OSError, UnicodeDecodeError) as e:
            self._studio.said.emit(
                str(e) if isinstance(e, StudioError) else tr("That file could not be read. Save it as CSV in UTF-8.")
            )
            return
        self.save()
        merged = {(lang, a): b for lang, a, b in self._ctx.shelf.lexicon()} | {(lang, a): b for lang, a, b in new}
        self._ctx.shelf.set_lexicon([(lang, a, b) for (lang, a), b in merged.items()])
        self._ctx.reload_lexicon()
        self._load()
        self._studio.settings_changed.emit()
        self._studio.said.emit(tr("Imported {}.").format(count(len(new), tr("word"))))

    def _export(self) -> None:
        self.save()
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export words"), str(self._ctx.output_dir() / "pronunciation.csv"), "CSV (*.csv)"
        )
        if path:
            try:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text(lexicon.to_csv(self._ctx.shelf.lexicon()), "utf-8-sig", newline="")
                self._studio.said.emit(tr("Saved {}").format(Path(path).name))
            except OSError:
                self._studio.said.emit(tr("Could not save there. Choose another folder."))
