from __future__ import annotations

import csv
import os
import subprocess
import sys
import time
from dataclasses import replace

import httpx
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QPushButton

from fab_voice_studio.audio import ffmpeg
from fab_voice_studio.domain.documents import NATURAL
from fab_voice_studio.domain.models import Control, VoiceRef
from fab_voice_studio.storage.database import Database
from fab_voice_studio.storage.repositories import Scripts
from fab_voice_studio.ui import dialogs
from fab_voice_studio.ui.dialogs import ExportDialog
from fakes import FakeEngine


def test_voices_can_be_found_filtered_and_used(make):
    w = make()
    w.go("voices")
    v = w.pages["voices"].list
    offline = [r.voice.name for r in v.rows if r.voice.engine == "piper"]
    assert offline == ["Offline speaker 9", "Offline speaker 12"]  # by number, not by letter
    assert {r.voice.engine for r in v.rows} == {"edge", "piper"} and len(v.rows) == 40 and v.more.isVisible()
    v.search.setText("naba")
    assert [r.voice.name for r in v.rows] == ["Nabanita"]
    v.rows[0].heart.click()
    v.search.clear()
    v.engine.setCurrentIndex(v.engine.findData("*"))
    assert [r.voice.name for r in v.rows] == ["Nabanita"]
    v.rows[0].use.click()
    assert w.studio.script.voice == VoiceRef("edge", "bn-BD-NabanitaNeural") and w.stack.currentWidget() is w.studio_page
    w.go("voices")
    v.engine.setCurrentIndex(0)
    v.search.setText("nobody")
    assert not v.rows and v.empty.isVisible()


def test_compare_keeps_to_one_language(make):
    w = make()
    w.go("voices")
    v = w.pages["voices"].list
    bn = [r for r in v.rows if r.voice.language == "bn"]
    en = next(r for r in v.rows if r.voice.language == "en")
    for r in bn[:4]:
        r.compare.setChecked(True)
    assert len(v.ticked) == 3 and w.pages["voices"].tray.isVisible()
    en.compare.setChecked(True)
    assert v.ticked == [en.voice]


def test_preview_plays_and_stops(make, qtbot):
    w = make()
    w.go("voices")
    v = w.pages["voices"].list
    v.rows[0].hear.click()
    qtbot.waitUntil(lambda: w.player.preview == v.rows[0].voice and not w.player.preview_waiting, timeout=4000)
    qtbot.waitUntil(lambda: w.player.preview is None, timeout=6000)


def test_library_renames_deletes_restores_and_reuses(generated, qtbot, recycled):
    w = generated
    w.go("library")
    page = w.pages["library"]
    r = w.ctx.library.renders.search()[0]
    name = next(e for e in page.findChildren(QLineEdit) if e.text() == r.title)
    name.setText("পর্ব ১")
    name.editingFinished.emit()
    assert w.ctx.library.renders.get(r.id).title == "পর্ব ১"
    assert page._made_by(r) == "Brian (multilingual) (Edge)"
    page.search.setText("সুন্দরবন")
    page.fill()
    assert page.list.count() == 1
    page._delete(r)
    assert page.list.count() == 0 and r.path.exists()
    w.toast._button.click()
    assert page.list.count() == 1 and r.path.exists() and not recycled
    page._reuse(r)
    assert len(w.studio.script.blocks) == 3 and w.stack.currentWidget() is w.studio_page
    page._delete(r)
    w.toast._expire()
    assert recycled == [r.path]


def test_library_says_when_a_file_is_gone(generated):
    w = generated
    r = w.ctx.library.renders.search()[0]
    r.path.unlink()
    w.go("library")
    assert "Locate" in [b.text() for b in w.pages["library"].findChildren(QPushButton)]


def test_export_writes_the_chosen_format(generated, qtbot, tmp_path):
    w = generated
    w.ctx.settings.output_dir = str(tmp_path / "out")
    for kind in ("mp3", "wav", "srt", "vtt"):
        d = ExportDialog(w, w.ctx, w.player.track, w.say)
        d.formats[kind].setChecked(True)
        d.go.click()
        qtbot.waitUntil(lambda d=d: d.result() == 1, timeout=5000)
    files = {p.suffix: p for p in (tmp_path / "out").iterdir()}
    assert set(files) == {".mp3", ".wav", ".srt", ".vtt"} and w.toast.text.startswith("Saved সুন্দরবন")
    assert abs(ffmpeg.probe(files[".wav"]).duration - w.player.track.duration) < 0.02
    assert "৬০%" in files[".srt"].read_text("utf-8-sig")


def test_pronunciation_changes_what_the_engine_is_given(generated, qtbot, monkeypatch, tmp_path):
    w = generated
    w.go("words")
    page = w.pages["words"]
    page._add("সুন্দরবন", "শুন্দরবন")
    page.save()
    assert [w.studio.status(b).kind for b in w.studio.script.blocks] == ["stale", "ready", "ready"]
    page.test.setPlainText("সুন্দরবন ৫")
    assert "শুন্দরবন" in page.heard.text() and "পাঁচ" in page.heard.text()
    out = tmp_path / "words.csv"
    monkeypatch.setattr("fab_voice_studio.ui.words_page.QFileDialog.getSaveFileName", lambda *a: (str(out), ""))
    page._export()
    assert any("শুন্দরবন" in row for row in csv.reader(out.read_text("utf-8-sig").splitlines()))
    monkeypatch.setattr("fab_voice_studio.ui.words_page.QFileDialog.getOpenFileName", lambda *a: (str(out), ""))
    page._import()
    assert len(page._rows) == 1


def test_settings_report_engines_and_take_choices(make, qtbot):
    w = make()
    w.go("settings")
    page = w.pages["settings"]
    qtbot.waitUntil(lambda: page.states["edge"].text() == "Working", timeout=3000)
    page._theme("dark")
    page._theme("light")
    page._set("when_unreachable", "never", True)
    w.ctx.set_mode("offline")
    w.studio.settings_changed.emit()
    w.go("studio")
    assert w.studio_page.note.isVisible() and not w.studio_page.note_go.isVisible()


def test_a_paid_run_asks_first(make, monkeypatch):
    asked = []
    monkeypatch.setattr(dialogs, "ask", lambda parent, title, text, yes, no="": asked.append(text) or False)
    w = make(paid=True)
    w.ctx.settings.confirm_chars = 10
    w.studio_page.generate()
    assert len(asked) == 1 and not w.studio.bridge.busy and not w.ctx.engines["edge"].calls


def test_the_first_online_run_says_where_text_goes(make, monkeypatch):
    asked = []
    monkeypatch.setattr(dialogs, "ask", lambda parent, title, text, yes, no="": asked.append(text) or False)
    w = make()
    w.ctx.settings.told_about = []
    w.studio_page.generate()
    assert "Microsoft" in asked[0] and not w.ctx.engines["edge"].calls


def test_offline_mode_touches_no_network(make, qtbot, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used")

    w = make()
    w.ctx.set_mode("offline")
    monkeypatch.setattr(httpx.Client, "send", refuse)
    w.studio.set_voice(VoiceRef("piper", "bn_BD-google-medium#9"))
    for page in ("voices", "settings", "library", "studio"):
        w.go(page)
    w.studio_page.generate()
    qtbot.waitUntil(lambda: w.player.track is not None, timeout=6000)
    assert not w.ctx.engines["edge"].calls


def test_shortcuts(generated, qtbot, monkeypatch):
    w = generated
    opened = []
    monkeypatch.setattr(w, "export", lambda track: opened.append(track))
    w.activateWindow()
    w.dock.wave.setFocus()
    qtbot.keyClick(w.dock.wave, Qt.Key.Key_Space)
    assert w.player.playing
    qtbot.keyClick(w.dock.wave, Qt.Key.Key_Space)
    assert not w.player.playing


KILLED = """
import sys, time
sys.path.insert(0, {tests!r})
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from fakes import engines
from fab_voice_studio.context import Context
from fab_voice_studio.ui.main_window import MainWindow
from fab_voice_studio.ui.theme import theme
app = QApplication([])
ctx = Context(lambda p: None, engines())
theme.start(app, "light")
w = MainWindow(ctx)
w.show()
e = next(iter(w.studio_page.views.values())).edit
QTimer.singleShot(100, lambda: (QTest.keyClicks(e, "Saved before the crash"), print("typed", flush=True)))
app.exec()
"""


def test_a_script_survives_a_forced_close(home, tmp_path):
    env = {**os.environ, "FAB_VOICE_HOME": str(home), "PYTHONPATH": "src"}
    p = subprocess.Popen(
        [sys.executable, "-c", KILLED.format(tests=os.path.abspath("tests"))], stdout=subprocess.PIPE, env=env, text=True
    )
    assert p.stdout.readline().strip() == "typed"
    time.sleep(1.5)
    p.kill()
    p.wait()
    db = Database(home / "studio.db")
    s = Scripts(db)
    assert "Saved before the crash" in [b.text for i, *_ in s.recent("bn", 5) for b in s.load(i).blocks]
    db.close()


def test_content_preset_brings_its_voice_and_short_pauses(make, qtbot):
    w = make()
    st, side = w.studio, w.studio_page.side
    st.set_voice(VoiceRef("edge", "bn-BD-NabanitaNeural"))
    st.set_voice(VoiceRef("piper", "bn_BD-google-medium#9"), st.script.blocks[1].id)
    side.preset.setCurrentIndex(side.preset.findData("Bangla content audio"))
    side._pick_preset()
    s = st.script
    assert s.voice.id == "bn-BD-PradeepNeural" and s.blocks[1].voice.engine == "piper"
    assert (s.values["speed"], s.values["gap_ms"], s.blocks[0].pause_ms) == (0.87, NATURAL, 500)
    assert (
        side.preset.currentText() == "Bangla content audio"
        and side.gap.currentData() == NATURAL
        and "Pradeep" in side.card.name.text()
    )
    side.gap.setCurrentIndex(side.gap.findData(600))
    side.gap.activated.emit(side.gap.currentIndex())
    assert st.script.values["gap_ms"] == 600 and side.preset.currentText() == "Custom"
    st.apply_preset("Documentary")
    assert side.gap.currentData() == NATURAL and st.script.voice.id == "bn-BD-PradeepNeural"
    st.switch("en")
    assert side.preset.findData("Bangla content audio") < 0 and side.preset.findData("Documentary") >= 0


def test_conversation_preset_uses_a_voice_that_talks(make, qtbot):
    brian = "en-US-BrianMultilingualNeural"
    w = make(voices=[("bn-BD-PradeepNeural", "Pradeep", "bn"), (brian, "Brian", "bn"), (brian, "Brian", "en")])
    w.studio.apply_preset("Bangla conversation")
    s = w.studio.script
    assert s.voice == VoiceRef("edge", brian) and s.values["gap_ms"] == NATURAL
    rows = [r for r in w.pages["voices"].list.rows if r.voice.id == brian]
    assert {r.voice.language for r in rows} == {"bn", "en"}
    rows[0]._host.hear(rows[0].voice)  # only the row that was pressed shows it is playing
    qtbot.waitUntil(lambda: w.player.preview == rows[0].voice and not w.player.preview_waiting, timeout=4000)
    assert [r.name.property("kind") for r in rows] == ["warnname", "name"]
    w.player.stop_preview()


def test_first_use_of_gemini_says_that_people_may_read_the_text(make, monkeypatch):
    w, seen = make(), []
    w.ctx.engines["gemini"] = FakeEngine("gemini", paid=True)
    monkeypatch.setattr(dialogs, "ask", lambda parent, title, text, yes: seen.append(text) or True)
    assert dialogs.may_contact(w, w.ctx, "gemini") and dialogs.may_contact(w, w.ctx, "gemini")
    assert len(seen) == 1 and "sent to Google" in seen[0] and "people may read" in seen[0]


def test_choosing_a_way_of_speaking(make, qtbot):
    w = make()
    engine = w.ctx.engines["edge"]
    ways = Control("saying", "Way of speaking", 0, 2, 1, 0, "choice", choices=("Chatty", "Calm", "Excited"))
    engine.caps = replace(engine.caps, controls=(ways,))
    side = w.studio_page.side
    side._drawn = None
    side.sync()
    box = side.sliders["saying"].box
    assert [box.itemText(i) for i in range(box.count())] == ["Chatty", "Calm", "Excited"] and box.currentText() == "Chatty"
    box.setCurrentIndex(2)
    box.activated.emit(2)
    assert w.studio.script.values["saying"] == 2 and side.preset.currentText() == "Custom"
    w._undo("undo")
    qtbot.waitUntil(lambda: box.currentText() == "Chatty", timeout=1000)


def test_content_preset_says_when_its_voice_is_missing(make, qtbot):
    w = make()
    said = []
    w.studio.said.connect(said.append)
    w.ctx.set_mode("offline")
    before = w.studio.script.voice
    w.studio.apply_preset("Bangla content audio")
    assert w.studio.script.voice == before and w.studio.script.values["gap_ms"] == NATURAL and "only its settings" in said[-1]
