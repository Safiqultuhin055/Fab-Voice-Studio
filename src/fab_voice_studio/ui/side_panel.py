"""Voice tab and History tab. Controls are drawn from the engine's capabilities and nothing else."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QInputDialog, QStackedWidget, QWidget

from ..domain.documents import INNER_PAUSES, LOUDNESS, Preset, new_id
from ..domain.models import LANGUAGES, StudioError, VoiceRef
from ..i18n import clock, tr
from ..storage.repositories import Render
from .helper import Helper
from .player import Player
from .session import Studio
from .widgets import (
    ControlChoice,
    ControlSlider,
    QuietCombo,
    Segmented,
    VoicePicture,
    button,
    clear,
    column,
    frame,
    label,
    reveal,
    row,
    scroller,
    tool,
)


class Card(QWidget):
    clicked = Signal()

    def __init__(self, picture: VoicePicture, name: str, detail: str) -> None:
        super().__init__()
        self.picture, self.name, self.detail = picture, label(name, "name"), label(detail, "quiet", wrap=True)
        inner = row(picture, column(self.name, self.detail, gap=0), gap=12, margins=(12, 11, 12, 11))
        inner.setStretch(1, 1)
        self.setLayout(row(frame("card", inner)))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def mouseReleaseEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)


def field(name: str, *items: object) -> QWidget:
    w = QWidget()
    w.setLayout(column(label(name, "label"), *items, gap=4))  # type: ignore[arg-type]
    return w


def when(stamp: str) -> str:
    d = datetime.fromisoformat(stamp).astimezone()
    return f"{d.day} {d:%b %Y, %H:%M}"


class SidePanel(QWidget):
    def __init__(
        self, studio: Studio, player: Player, choose: Callable[[str], None], open_settings: Callable[[], None], helper: Helper
    ) -> None:
        super().__init__()
        self._studio, self._ctx, self._player, self._open_settings = studio, studio.ctx, player, open_settings
        self._drawn: tuple[object, ...] = ()
        self.sliders: dict[str, ControlSlider | ControlChoice | QCheckBox] = {}
        self.setFixedWidth(340)
        self.helper = helper
        self.tabs = Segmented([("voice", tr("Voice")), ("helper", tr("Helper")), ("history", tr("History"))], "voice")
        helper.counted.connect(self._count)
        helper.sync()
        self.card = Card(VoicePicture(), "", "")
        self.card.clicked.connect(lambda: choose(""))
        self.engine = QuietCombo()
        self.engine.setAccessibleName(tr("Engine"))
        for key, e in self._ctx.engines.items():
            self.engine.addItem(e.name, key)
        self.engine.activated.connect(lambda _: self._pick_engine(self.engine.currentData()))
        self.engine_note = label(kind="warn", wrap=True)
        self.engine_open = button(tr("Open Settings"), open_settings, size="sm")
        self.model = QuietCombo()
        self.model.setAccessibleName(tr("Model"))
        self.model.activated.connect(lambda _: self._pick_model())
        self.model_field = field(tr("Model"), self.model)
        self.preset = QuietCombo()
        self.preset.setAccessibleName(tr("Preset"))
        self.preset.activated.connect(lambda _: self._pick_preset())
        self.keep = button(tr("Save"), self._save_preset)
        self.drop = tool("bin", tr("Delete this preset"), self._delete_preset)
        presets = row(self.preset, self.keep, self.drop, gap=6)
        presets.setStretch(0, 1)
        self.controls = column(gap=14)
        self.loudness = QuietCombo()
        self.loudness.setAccessibleName(tr("Loudness"))
        for key, (name, _) in LOUDNESS.items():
            self.loudness.addItem(tr(name), key)
        self.loudness.activated.connect(lambda _: studio.set_loudness(self.loudness.currentData()))
        self.gap = QuietCombo()
        self.gap.setAccessibleName(tr("Pauses inside a paragraph"))
        for ms, name in INNER_PAUSES.items():
            self.gap.addItem(tr(name), ms)
        self.gap.activated.connect(lambda _: studio.set_gap(self.gap.currentData()))
        self.loud_note = label(kind="quiet", wrap=True)
        self.licence = label(kind="quiet", wrap=True)
        voice = QWidget()
        voice.setObjectName("plain")
        voice.setLayout(
            column(
                self.card,
                field(tr("Engine"), self.engine, self.engine_note, self.engine_open),
                self.model_field,
                field(tr("Preset"), presets),
                self.controls,
                field(tr("Pauses inside a paragraph"), self.gap),
                field(tr("Loudness"), self.loudness, self.loud_note),
                self.licence,
                None,
                gap=16,
                margins=(20, 4, 16, 20),
            )
        )
        self.history = column(gap=8, margins=(20, 4, 16, 20))
        past = QWidget()
        past.setObjectName("plain")
        past.setLayout(self.history)
        self.stack = QStackedWidget()
        self.stack.addWidget(scroller(voice))
        self.stack.addWidget(scroller(past))
        self.stack.addWidget(scroller(helper))
        self.tabs.picked.connect(self._tab)
        head = row(self.tabs, margins=(20, 14, 20, 8))
        self.setLayout(row(frame("side", column(head, self.stack, gap=0))))
        studio.settings_changed.connect(self.sync)
        studio.rebuilt.connect(self.sync)
        studio.rendered.connect(lambda _: self._tab("history") if self.stack.currentIndex() == 1 else None)
        self.sync()

    def _tab(self, key: str) -> None:
        if key == "history":
            clear(self.history)
            items = self._ctx.library.renders.search(limit=20)
            for r in items:
                self.history.addWidget(self._past(r))
            if not items:
                self.history.addWidget(label(tr("Generated audio shows up here."), "quiet", wrap=True))
            self.history.addStretch(1)
        self.stack.setCurrentIndex({"voice": 0, "history": 1, "helper": 2}[key])

    def _count(self, n: int) -> None:
        tab, bangla = self.tabs.buttons["helper"], self._studio.language == "bn"
        tab.setText(tr("Helper") + (f" {n}" if n else ""))
        tab.setToolTip(tr("Suggestions that make the script sound like someone talking"))
        reveal(tab, bangla)
        if not bangla and tab.isChecked():
            self.tabs.select("voice")
            self._tab("voice")

    def _past(self, r: Render) -> Card:
        ref = VoiceRef(*r.blocks[0]["voice"])
        c = Card(VoicePicture(self._ctx.book.facts(ref)), r.title, f"{r.voices}\n{clock(r.duration)}, {when(r.created_at)}")

        def play() -> None:
            try:
                self._player.load(self._ctx.library.track(r))
                self._player.play()
            except StudioError as e:
                self._studio.said.emit(str(e))

        c.clicked.connect(play)
        return c

    def sync(self) -> None:
        s, book = self._studio.script, self._ctx.book
        ref = s.voice
        v, facts = book.get(ref, s.language), book.facts(ref)
        caps, e = self._studio.capabilities(), self._ctx.engines[ref.engine]
        self.card.picture.show_facts(facts)
        self.card.name.setText(book.name(ref))
        place = ", ".join(x for x in (v.region, v.gender) if x) if v else ""
        self.card.detail.setText(
            "\n".join(
                (
                    place or tr("Region and gender not stated"),
                    f"{f'{facts.hz} Hz, ' if facts.hz else ''}{tr('online') if caps.needs_network else tr('offline')}",
                )
            )
        )
        self.engine.setCurrentIndex(self.engine.findData(ref.engine))
        self.engine_note.hide()
        self.engine_open.hide()
        self.licence.setText(" ".join(x for x in (caps.note, v.licence if v else "") if x))
        self._sync_models(ref.engine)
        self._sync_presets()
        model = self._ctx.generator.model_for(s, ref.engine)
        if self._drawn != (e.key, model):
            self._drawn = (e.key, model)
            self._draw_controls(caps.controls)
        values = caps.settle(s.values)
        for key, w in self.sliders.items():
            if isinstance(w, ControlChoice):
                w.set(values[key])
            elif isinstance(w, ControlSlider):
                if not w.slider.isSliderDown():
                    w.set(values[key])
            else:
                w.blockSignals(True)
                w.setChecked(bool(values[key]))
                w.blockSignals(False)
        self.gap.setCurrentIndex(max(0, self.gap.findData(int(s.values.get("gap_ms", 0)))))
        self.loudness.setCurrentIndex(self.loudness.findData(s.loudness))
        self.loud_note.setText(
            tr("Raw audio differs by up to 10 LUFS between engines, so mixed voices will jump in volume.")
            if s.loudness == "off"
            else tr("Every voice is levelled to the same target.")
        )

    def _draw_controls(self, controls) -> None:  # type: ignore[no-untyped-def]
        clear(self.controls)
        self.sliders = {}
        for c in controls:
            if c.unit == "switch":
                w: ControlSlider | ControlChoice | QCheckBox = QCheckBox(tr(c.label))
                w.toggled.connect(lambda on, k=c.key: self._studio.set_value(k, float(on)))  # type: ignore[union-attr]
            else:
                w = ControlChoice(c, c.default) if c.choices else ControlSlider(c, c.default)
                w.changed.connect(lambda value, k=c.key: self._studio.set_value(k, value))
            self.sliders[c.key] = w
            self.controls.addWidget(w)

    def _sync_models(self, engine: str) -> None:
        models = self._ctx.engines[engine].models()
        reveal(self.model_field, bool(models))
        lang = self._studio.language
        self.model.clear()
        for n, m in enumerate(models):
            ok = lang in m.languages
            self.model.addItem(m.name if ok else tr("{} (no {})").format(m.name, LANGUAGES[lang]), m.id)
            self.model.model().item(n).setEnabled(ok)  # type: ignore[attr-defined]
        self.model.setCurrentIndex(self.model.findData(self._ctx.generator.model_for(self._studio.script, engine)))

    def _pick_model(self) -> None:
        self._studio.set_model(self._studio.script.voice.engine, self.model.currentData())

    def _pick_engine(self, key: str) -> None:
        """Move to the voice in that engine whose pitch is closest to the current one."""
        s, book = self._studio.script, self._ctx.book
        if key == s.voice.engine:
            return
        found = [v for v in book.all(s.language) if v.engine == key]
        if not found:
            self.engine.setCurrentIndex(self.engine.findData(s.voice.engine))
            why = (
                tr("No offline voice for this language yet. Download one in Settings.")
                if key == "piper"
                else tr("{} needs your own key. Add it in Settings.").format(self._ctx.engines[key].name)
            )
            self.engine_note.setText(why)
            self.engine_note.show()
            self.engine_open.show()
            return
        want = book.facts(s.voice).hz or 0
        self._studio.set_voice(min(found, key=lambda v: abs((book.facts(v.ref).hz or 9999) - want)).ref)

    def _sync_presets(self) -> None:
        mine = {p.name for p in self._ctx.shelf.presets()}
        self.preset.clear()
        for p in self._ctx.presets(self._studio.language):
            self.preset.addItem(tr(p.name), p.name)
        name = self._studio.script.preset
        if not name or self.preset.findData(name) < 0:
            self.preset.addItem(tr("Custom"), "")
            name = ""
        self.preset.setCurrentIndex(self.preset.findData(name))
        reveal(self.keep, not name)
        reveal(self.drop, name in mine)

    def _pick_preset(self) -> None:
        if name := self.preset.currentData():
            self._studio.apply_preset(name)

    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, tr("Save preset"), tr("Name"))
        name = name.strip()
        if not ok or not name:
            return
        if name in {p.name for p in self._ctx.presets() if p.built_in}:
            self._studio.said.emit(tr("That name belongs to a built-in preset. Choose another."))
            return
        s = self._studio.script
        self._ctx.shelf.save_preset(Preset(new_id(), name, {**s.values, "pause_ms": s.blocks[0].pause_ms}))
        s.preset = name
        self.sync()

    def _delete_preset(self) -> None:
        self._ctx.shelf.delete_preset(self.preset.currentData())
        self._studio.script.preset = ""
        self.sync()
