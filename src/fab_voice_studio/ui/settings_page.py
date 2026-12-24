"""Engines, keys, offline voices, output and housekeeping."""

from __future__ import annotations

import platform
import zipfile
from collections.abc import Callable
from pathlib import Path

import PySide6
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QComboBox, QFileDialog, QLineEdit, QProgressBar, QRadioButton, QSpinBox, QWidget

from .. import __version__, paths
from ..domain.documents import LOUDNESS
from ..domain.models import LANGUAGES, EngineStatus
from ..engines.elevenlabs import ElevenLabsEngine
from ..i18n import tr
from . import bridge, dialogs
from .session import Studio
from .side_panel import QuietCombo, field, when
from .theme import theme
from .widgets import Centred, button, clear, column, label, restyle, reveal, row, rule, scroller

ABOUT = {
    "edge": "Online, no key. An unofficial route to Microsoft’s voices, so move to Azure Speech before you sell what you make with it.",
    "piper": "Offline. Nothing leaves this PC. Speed control and sentence timings; no pitch control.",
    "gemini": "Online. Speaks Bangla in many voices and ways of speaking. Needs your own key from Google AI Studio, which has a free tier. On the free tier Google may use your text and audio and people may read it, so keep private scripts out.",
    "elevenlabs": "Online, paid by the character. Needs your own key. Eleven v4 and v3 list Bangla as supported.",
    "azure": "Online, official, paid beyond a free monthly allowance. The same Microsoft voices with a proper licence. Needs a key and a region.",
}
LICENCES = "PySide6 (LGPL-3.0), edge-tts (LGPL-3.0 and MIT), httpx (BSD-3), keyring (MIT), NumPy (BSD-3), regex (Apache-2.0), FFmpeg (LGPL-2.1 or later build), Piper (GPL-3.0, separate program), Anek Bangla font (SIL Open Font License 1.1)."


class SettingsPage(QWidget):
    def __init__(self, studio: Studio, said: Callable[..., None], voices_changed: Callable[[], None]) -> None:
        super().__init__()
        self.setObjectName("page")
        self._studio, self._ctx, self._said, self._voices_changed = studio, studio.ctx, said, voices_changed
        self.states: dict[str, QWidget] = {}
        self.keys: dict[str, QLineEdit] = {}
        self._downloads: dict[str, bridge.Task] = {}
        left = column(label(tr("Engines"), "h2"), gap=10)
        for key in self._ctx.engines:
            left.addWidget(rule())
            left.addLayout(self._engine(key))
        left.addStretch(1)
        right = column(gap=22)
        for w in (self._fallback(), self._output(), self._look(), self._storage(), self._about()):
            right.addLayout(w)
        right.addStretch(1)
        both = row(left, right, gap=44)
        both.setStretch(0, 1)
        both.setStretch(1, 1)
        page = Centred(1160)
        page.body.addWidget(label(tr("Settings"), "h1"))
        page.body.addLayout(both)
        page.body.addStretch(1)
        self.setLayout(column(scroller(page)))

    def refresh(self) -> None:
        self._size()
        self._fill_models()
        for key in self._ctx.engines:
            self._check(key)

    # engines
    def _engine(self, key: str) -> object:
        e = self._ctx.engines[key]
        state = label(tr("Checking…"), "quiet", wrap=True)
        self.states[key] = state
        box = column(
            row(label(e.name, "label"), None, button(tr("Test"), lambda: self._check(key, True), size="sm")),
            state,
            label(tr(ABOUT.get(key, "")), "quiet", wrap=True),
            gap=4,
        )
        if e.capabilities(None).needs_key:
            box.addLayout(self._key(key))
        if key == "piper":
            self.models = column(gap=8)
            box.addLayout(self.models)
        return box

    def _key(self, key: str) -> object:
        entry = QLineEdit()
        entry.setEchoMode(QLineEdit.EchoMode.Password)
        entry.setAccessibleName(tr("{} key").format(self._ctx.engines[key].name))
        entry.returnPressed.connect(lambda: self._save_key(key))
        self.keys[key] = entry
        remove = button(tr("Remove"), lambda: self._remove_key(key))
        entry.setProperty("remove", remove)
        items: list[object] = [entry, button(tr("Save"), lambda: self._save_key(key)), remove]
        box = column(row(*items, gap=6), gap=6)  # type: ignore[arg-type]
        if key == "azure":
            self.region = QLineEdit(self._ctx.settings.azure_region)
            self.region.setPlaceholderText(tr("Region, for example southeastasia"))
            self.region.editingFinished.connect(self._save_region)
            box.addWidget(self.region)
        self._show_key(key)
        return box

    def _show_key(self, key: str) -> None:
        hint = self._ctx.secrets.hint(key)
        self.keys[key].clear()
        self.keys[key].setPlaceholderText(tr("Key saved, {}").format(hint) if hint else tr("Paste your key"))
        reveal(self.keys[key].property("remove"), bool(hint))

    def _save_key(self, key: str) -> None:
        value = self.keys[key].text().strip()
        if not value:
            return
        try:
            self._ctx.secrets.set(key, value)
        except Exception as e:
            self._said(str(e))
            return
        self._show_key(key)
        if dialogs.may_contact(self, self._ctx, key):
            self._check(key, True)

    def _remove_key(self, key: str) -> None:
        self._ctx.secrets.remove(key)
        self._ctx.book.forget(key)
        self._show_key(key)
        self._voices_changed()
        self._check(key)

    def _save_region(self) -> None:
        region = self.region.text().strip().lower().replace(" ", "")
        self.region.setText(region)
        if region != self._ctx.settings.azure_region:
            self._ctx.settings.azure_region = region
            self._ctx.store.save()
            self._check("azure", True)

    def _check(self, key: str, reload: bool = False) -> None:
        """Ask the engine how it is. A test by hand also reloads its voices and clears an earlier fault."""
        e, shown = self._ctx.engines[key], self.states[key]
        shown.setText(tr("Checking…"))  # type: ignore[attr-defined]
        restyle(shown, kind="quiet")

        def work(_: bridge.Task) -> EngineStatus:
            found = e.status()
            if found.state == "ready" and reload:
                if isinstance(e, ElevenLabsEngine):
                    e.refresh_models()
                self._ctx.book.refresh(key)
            return found

        def done(s: EngineStatus) -> None:
            shown.setText(s.message)  # type: ignore[attr-defined]
            restyle(shown, kind={"ready": "ok", "unreachable": "warn"}.get(s.state, "quiet"))
            if s.state == "ready":
                self._ctx.policy.down.pop(key, None)
            if reload:
                self._voices_changed()

        def failed(message: str) -> None:
            shown.setText(message)  # type: ignore[attr-defined]
            restyle(shown, kind="warn")

        bridge.run(self, work, done, failed)

    # offline voices
    def _fill_models(self) -> None:
        clear(self.models)
        om = self._ctx.offline_models
        for m, info in om.catalog.items():
            holder = QWidget()
            detail = (
                f"{LANGUAGES[info['language']]}, {om.size(m) / 1e6:.0f} MB"
                + (f", {len(info['speakers'])} speakers" if len(info["speakers"]) > 1 else "")
                + f". {info['licence_note']}"
            )
            name = info["name"] if len(info["speakers"]) == 1 else tr("Bangla offline voices")
            if m in self._downloads:
                bar = QProgressBar(textVisible=False, maximum=1000)
                bar.setObjectName(f"bar-{m}")
                action: QWidget = button(tr("Cancel"), lambda m=m: self._downloads[m].cancel.cancel(), size="sm")
            else:
                bar = None
                action = (
                    button(tr("Remove"), lambda m=m: self._remove_model(m), size="sm")
                    if om.installed(m)
                    else button(tr("Download"), lambda m=m: self._download(m), size="sm", icon_name="save")
                )
            top = row(column(label(name, "label"), label(detail, "quiet", wrap=True), gap=0), action, gap=10)
            top.setStretch(0, 1)
            holder.setLayout(column(top, *([bar] if bar else []), gap=4))
            self.models.addWidget(holder)

    def _download(self, m: str) -> None:
        om, info = self._ctx.offline_models, self._ctx.offline_models.catalog[m]
        text = tr("{:.0f} MB from Hugging Face. Licence: {}").format(om.size(m) / 1e6, info["licence_note"])
        if not dialogs.ask(self, tr("Download this voice?"), text, tr("Download")):
            return

        def step(value: tuple[int, int]) -> None:
            if bar := self.findChild(QProgressBar, f"bar-{m}"):
                bar.setValue(round(value[0] / value[1] * 1000))

        def end(message: str) -> None:
            self._downloads.pop(m, None)
            self._ctx.book.refresh("piper")
            self._fill_models()
            self._check("piper")
            self._voices_changed()
            if message:
                self._said(message)

        def work(t: bridge.Task) -> None:
            last = 0

            def progress(done: int, total: int) -> None:
                nonlocal last
                if done - last > total / 300 or done == total:
                    last = done
                    t.report((done, total))

            om.download(m, progress, t.cancel)

        self._downloads[m] = bridge.run(self, work, lambda _: end(tr("Voice installed. It works without internet.")), end, step)
        self._fill_models()

    def _remove_model(self, m: str) -> None:
        if dialogs.ask(
            self,
            tr("Remove this voice?"),
            tr("Its files are deleted from this PC. You can download it again later."),
            tr("Remove"),
        ):
            self._ctx.engines["piper"].close()  # type: ignore[attr-defined]
            self._ctx.offline_models.remove(m)
            self._ctx.book.refresh("piper")
            self._fill_models()
            self._check("piper")
            self._voices_changed()

    # everything else
    def _fallback(self) -> object:
        box = column(label(tr("When a voice can’t be reached"), "h2"), gap=4)
        for key, name, note in (
            ("ask", tr("Ask me first"), tr("Shows the closest voice that works and waits for you.")),
            ("never", tr("Stop and tell me"), tr("Never offers another voice.")),
        ):
            r = QRadioButton(name)
            r.setChecked(self._ctx.settings.when_unreachable == key)
            r.toggled.connect(lambda on, k=key: on and self._set("when_unreachable", k, True))
            box.addWidget(r)
            box.addWidget(label(note, "quiet", wrap=True))
        return box

    def _set(self, name: str, value: object, redraw: bool = False) -> None:
        setattr(self._ctx.settings, name, value)
        self._ctx.store.save()
        if redraw:
            self._studio.settings_changed.emit()

    def _combo(self, name: str, options: list[tuple[object, str]], current: object, on: Callable[[object], object]) -> QComboBox:
        c = QuietCombo()
        c.setAccessibleName(name)
        for key, text in options:
            c.addItem(text, key)
        c.setCurrentIndex(max(0, c.findData(current)))
        c.activated.connect(lambda _: on(c.currentData()))
        return c

    def _output(self) -> object:
        s = self._ctx.settings
        self.folder = label(str(self._ctx.output_dir()), "quiet", wrap=True, select=True)
        place = row(self.folder, button(tr("Change"), self._pick_folder, size="sm"), gap=10)
        place.setStretch(0, 1)
        limit = QSpinBox(minimum=0, maximum=1_000_000, singleStep=500, value=s.confirm_chars)
        limit.setMinimumHeight(44)
        limit.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        limit.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        limit.setGroupSeparatorShown(True)
        limit.valueChanged.connect(lambda v: self._set("confirm_chars", v))
        self.format = self._combo(
            tr("Format"),
            [(k, f[0]) for k, f in dialogs.FORMATS.items()],
            s.export_format,
            lambda v: self._set("export_format", v),
        )
        self.loud = self._combo(
            tr("Loudness"), [(k, tr(n)) for k, (n, _) in LOUDNESS.items()], s.loudness, lambda v: self._set("loudness", v)
        )
        return column(
            label(tr("Output"), "h2"),
            label(tr("Export folder"), "label"),
            place,
            field(tr("Usual format"), self.format),
            field(tr("Loudness for new scripts"), self.loud),
            field(tr("Ask before a paid run longer than this many characters"), limit),
            gap=10,
        )

    def _pick_folder(self) -> None:
        if found := QFileDialog.getExistingDirectory(self, tr("Choose a folder"), str(self._ctx.output_dir())):
            self._set("output_dir", found)
            self.folder.setText(found)

    def _look(self) -> object:
        c = self._combo(
            tr("Theme"),
            [("system", tr("Same as Windows")), ("light", tr("Light")), ("dark", tr("Dark"))],
            self._ctx.settings.theme,
            self._theme,
        )
        return column(label(tr("Theme"), "h2"), c, gap=8)

    def _theme(self, choice: object) -> None:
        self._set("theme", choice)
        theme.apply(str(choice))

    def _storage(self) -> object:
        self.size = label(kind="quiet", wrap=True)
        return column(
            label(tr("Storage"), "h2"),
            self.size,
            row(
                button(tr("Clear cache"), self._clear, size="sm"),
                button(
                    tr("Open data folder"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.home()))), size="sm"
                ),
                button(tr("Save diagnostics"), self._diagnostics, size="sm"),
                None,
            ),
            gap=8,
        )

    def _size(self) -> None:
        self.size.setText(
            tr("Cached speech and previews: {:.1f} MB. Clearing it does not touch your takes or your library.").format(
                self._ctx.cache_size() / 1e6
            )
        )

    def _clear(self) -> None:
        self._ctx.clear_cache()
        theme.apply()
        self._size()

    def _diagnostics(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save diagnostics"), str(self._ctx.output_dir() / "fab-voice-diagnostics.zip"), "ZIP (*.zip)"
        )
        if path:
            write_diagnostics(Path(path), self._ctx.book.dates)
            self._said(tr("Saved. It holds versions and the log, not your scripts or keys."))

    def _about(self) -> object:
        dates = ", ".join(f"{self._ctx.engines[k].name} {when(d) if 'T' in d else d}" for k, d in self._ctx.book.dates.items())
        keys = "Ctrl+Enter generate, Ctrl+K choose voice, Space play or pause, Ctrl+E export, Ctrl+S save, Ctrl+Z and Ctrl+Y undo and redo, Alt+Up and Alt+Down move paragraph."
        return column(
            label(tr("About"), "h2"), label(f"Fab Voice Studio {__version__}, DBL Digital", "label"), label(tr("Voice lists updated: {}").format(dates or tr("never")), "quiet", wrap=True), label(tr("Keyboard: ") + keys, "quiet", wrap=True),
            label(tr("Built with: ") + LICENCES, "quiet", wrap=True), row(button(tr("Copy audio credits"), self._credits, size="sm"), None), gap=8,
        )  # fmt: skip

    def _credits(self) -> None:
        QGuiApplication.clipboard().setText(credits(self._ctx.offline_models.catalog))
        self._said(tr("Credits copied. Paste them in your video description when you use an offline Bangla voice."))


def credits(catalog: dict) -> str:
    lines = [
        f"Voice: Piper {m}. {i['licence_note']} {i['licence_url']}" for m, i in catalog.items() if i["commercial_use"] == "credit"
    ]
    return "\n".join(
        [*lines, "Speech data: OpenSLR 37 (CC BY-SA 4.0) https://www.openslr.org/37/ and CMU Indic http://festvox.org/cmu_indic/"]
    )


def write_diagnostics(path: Path, dates: dict[str, str]) -> None:
    facts = [
        f"Fab Voice Studio {__version__}",
        f"Windows {platform.version()}",
        f"Python {platform.python_version()}",
        f"PySide6 {PySide6.__version__}",
        f"Voice lists {dates}",
    ]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("versions.txt", "\n".join(facts))
        for f in paths.folder("logs").glob("*.log*"):
            z.write(f, f.name)


__all__ = ["Qt", "SettingsPage", "credits", "write_diagnostics"]
