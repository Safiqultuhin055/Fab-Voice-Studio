from __future__ import annotations

import time

from PySide6.QtCore import QMimeData, Qt, QTimer
from PySide6.QtGui import QTextCursor

from fab_voice_studio import paths
from fab_voice_studio.domain.models import EngineRejected, EngineUnavailable, VoiceRef
from fab_voice_studio.storage.database import Database
from fab_voice_studio.storage.repositories import Scripts

PIPER_9 = VoiceRef("piper", "bn_BD-google-medium#9")
NABANITA = VoiceRef("edge", "bn-BD-NabanitaNeural")


def texts(w):
    return [b.text for b in w.studio.script.blocks]


def kinds(w):
    return [w.studio.status(b).kind for b in w.studio.script.blocks]


def edit(w, n):
    return w.studio_page.views[w.studio.script.blocks[n].id].edit


def finish(w, qtbot):
    qtbot.waitUntil(lambda: not w.studio.bridge.busy, timeout=8000)


def test_the_caret_moves_by_whole_bangla_letters(make, qtbot):
    e = edit(make(["স্ক্রিপ্ট"]), 0)
    e.setFocus()
    e.moveCursor(QTextCursor.MoveOperation.Start)
    presses = 0
    while not e.textCursor().atEnd() and presses < 20:
        qtbot.keyClick(e, Qt.Key.Key_Right)
        presses += 1
    assert presses == 2


def test_typing_is_saved_and_can_be_undone(make, qtbot):
    w = make([""])
    e = edit(w, 0)
    e.setFocus()
    qtbot.keyClicks(e, "Hello there")
    assert texts(w) == ["Hello there"]
    qtbot.waitUntil(lambda: w.ctx.scripts.load(w.studio.script.id).blocks[0].text == "Hello there", timeout=3000)
    qtbot.keyClick(e, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert texts(w) != ["Hello there"] and e.toPlainText() == texts(w)[0]
    qtbot.keyClick(e, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert texts(w) == ["Hello there"] == [e.toPlainText()]


def test_enter_splits_and_backspace_joins(make, qtbot):
    w = make(["এক দুই তিন"])
    e = edit(w, 0)
    e.setFocus()
    e.place(len("এক দুই"))
    qtbot.keyClick(e, Qt.Key.Key_Return)
    assert texts(w) == ["এক দুই", "তিন"]
    second = edit(w, 1)
    second.setFocus()
    second.place(0)
    qtbot.keyClick(second, Qt.Key.Key_Backspace)
    assert texts(w) == ["এক দুই তিন"]
    w.studio.doc.undo.undo()
    assert texts(w) == ["এক দুই", "তিন"] and len(w.studio_page.views) == 2
    w.studio.doc.undo.undo()
    assert texts(w) == ["এক দুই তিন"]


def test_pasting_blank_lines_makes_paragraphs(make):
    w = make(["আগে  পরে"])
    e = edit(w, 0)
    e.place(4)
    data = QMimeData()
    data.setText("এক।\r\n\r\nদুই।\r\n\r\n\r\nতিন।")
    e.insertFromMimeData(data)
    assert texts(w) == ["আগে এক।", "দুই।", "তিন। পরে"]


def test_generation_keeps_the_window_alive(make, qtbot):
    w = make(delay=0.25)
    gaps, last = [], [time.perf_counter()]

    def beat():
        gaps.append(time.perf_counter() - last[0])
        last[0] = time.perf_counter()

    timer = QTimer(interval=5)
    timer.timeout.connect(beat)
    timer.start()
    w.studio_page.generate()
    assert "making" in kinds(w) or w.studio.bridge.busy
    qtbot.waitUntil(lambda: w.player.playing, timeout=9000)
    timer.stop()
    assert kinds(w) == ["ready"] * 3
    assert max(gaps) < 0.25, f"window froze for {max(gaps) * 1000:.0f} ms"
    assert len(w.ctx.library.renders.search()) == 1


def test_only_the_changed_paragraph_is_made_again(generated, qtbot):
    w, engine = generated, generated.ctx.engines["edge"]
    assert len(engine.calls) == 3 and w.studio_page.go.text() == "Up to date"
    e = edit(w, 1)
    e.setFocus()
    e.moveCursor(QTextCursor.MoveOperation.End)
    qtbot.keyClicks(e, " Yes")
    assert kinds(w) == ["ready", "stale", "ready"]
    qtbot.waitUntil(lambda: w.studio_page.go.text() == "Generate 1 changed", timeout=2000)
    qtbot.keyClick(e, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: kinds(w) == ["ready"] * 3, timeout=5000)
    assert len(engine.calls) == 4


def test_undoing_an_edit_brings_its_audio_back(generated, qtbot):
    w = generated
    w.studio.set_text(w.studio.script.blocks[0].id, "নতুন কথা।")
    assert kinds(w)[0] == "stale"
    w.studio.doc.undo.undo()
    assert kinds(w) == ["ready"] * 3


def test_stop_ends_quickly_and_keeps_what_is_finished(make, qtbot):
    w = make([f"অনুচ্ছেদ {n} এখানে।" for n in range(8)], delay=0.4)
    w.studio_page.generate()
    qtbot.waitUntil(lambda: "ready" in kinds(w), timeout=5000)
    start = time.perf_counter()
    w.studio_page.go.click()
    finish(w, qtbot)
    assert time.perf_counter() - start < 1
    assert 0 < kinds(w).count("ready") < 8 and "making" not in kinds(w) and "failed" not in kinds(w)


def test_one_paragraph_can_have_its_own_voice_and_takes(generated, qtbot):
    w = generated
    b = w.studio.script.blocks[1]
    w.studio.set_voice(NABANITA, b.id)
    assert kinds(w) == ["ready", "stale", "ready"]
    w.studio_page.generate()
    qtbot.waitUntil(lambda: kinds(w) == ["ready"] * 3 and not w.studio.bridge.busy, timeout=5000)
    assert w.ctx.engines["edge"].calls[-1].voice_id == NABANITA.id
    w.studio_page.new_take(b.id)
    finish(w, qtbot)
    view = w.studio_page.views[b.id]
    assert view.which.text() == "Take 3 of 3"
    view.earlier.click()
    assert view.which.text() == "Take 2 of 3" and kinds(w)[1] == "ready"


def test_a_failure_names_the_paragraph_and_keeps_the_rest(make, qtbot):
    w = make()
    w.ctx.engines["edge"].error = lambda r, n: EngineRejected("The service refused this text.") if "স্বীকৃতি" in r.spoken else None
    w.studio_page.generate()
    finish(w, qtbot)
    assert kinds(w) == ["ready", "ready", "failed"]
    assert "refused" in w.studio_page.views[w.studio.script.blocks[2].id].state.text()


def test_when_the_internet_goes_it_asks_before_changing_voice(make, qtbot):
    w = make()
    w.ctx.generator.waits = (0, 0)
    w.ctx.engines["edge"].error = EngineUnavailable("No internet connection.")
    w.studio_page.generate()
    finish(w, qtbot)
    page, before = w.studio_page, w.studio.script.voice
    assert (
        page.note.isVisible()
        and "No internet connection." in page.note_text.text()
        and "Offline speaker 9" in page.note_text.text()
    )
    assert w.studio.script.voice == before and not w.ctx.engines["piper"].calls
    page.note_go.click()
    assert w.studio.script.voice == PIPER_9 and not page.note.isVisible()
    page.generate()
    qtbot.waitUntil(lambda: kinds(w) == ["ready"] * 3, timeout=5000)
    assert len(w.ctx.engines["piper"].calls) == 3


def test_offline_mode_blocks_online_voices(make):
    w = make()
    page = w.studio_page
    page.mode.setCurrentIndex(page.mode.findData("offline"))
    page._mode()
    assert page.note.isVisible() and not page.go.isEnabled() and not w.ctx.gate.is_open()
    page.note_other.click()
    assert not page.note.isVisible() and page.go.isEnabled() and w.ctx.settings.mode == "hybrid"


def test_the_spoken_word_is_lit_and_a_click_seeks(generated, qtbot):
    w = generated
    track, view = w.player.track, w.studio_page.views[w.studio.script.blocks[1].id]
    seg = track.segments[1]
    w.player.play()
    w.player._clock.stop()
    middle = (seg.words[2].start + seg.words[2].end) / 2
    w.player.position = middle
    w.studio_page._follow(middle)
    assert view.edit.live and view.edit._now == [2] and view.edit.isReadOnly()
    assert [v.edit.live for v in w.studio_page.views.values()].count(True) == 1
    view.edit.seek_word.emit(0)
    assert abs(w.player.position - seg.words[0].start) < 0.01
    w.player.pause()
    assert not view.edit.live and not view.edit.isReadOnly()


def test_playback_moves_and_reaches_the_end(generated, qtbot):
    p = generated.player
    p.seek(p.track.duration - 0.4)
    p.play()
    qtbot.waitUntil(lambda: not p.playing, timeout=4000)
    assert p.position == 0


def test_controls_follow_the_engine(make):
    w = make()
    side = w.studio_page.side
    assert set(side.sliders) == {"speed", "pitch_hz"}
    side._pick_engine("piper")
    assert w.studio.script.voice == PIPER_9 and set(side.sliders) == {"speed"}
    w.studio.doc.undo.undo()
    assert w.studio.script.voice.engine == "edge" and set(side.sliders) == {"speed", "pitch_hz"}


def test_the_generate_button_fits_the_smallest_window(make, qtbot):
    w = make()
    w.resize(w.minimumSize())
    qtbot.wait(50)
    page = w.studio_page
    right = page.go.mapTo(page, page.go.rect().topRight()).x()
    assert right <= page.width() - page.side.width()


def test_delete_and_move_can_be_undone(generated, qtbot):
    w = generated
    first, second, third = texts(w)
    w.studio_page.move_block(w.studio.script.blocks[0].id, 1)
    assert texts(w) == [second, first, third]
    w.studio_page.delete_block(w.studio.script.blocks[0].id)
    assert texts(w) == [first, third] and w.toast.text == "Paragraph deleted."
    w.toast._button.click()
    assert texts(w) == [second, first, third] and kinds(w) == ["ready"] * 3


def test_closing_during_generation_is_quick_and_keeps_the_script(make, qtbot):
    w = make(delay=1.0)
    w.studio.set_title("Half done")
    w.studio_page.generate()
    qtbot.waitUntil(lambda: "making" in kinds(w), timeout=3000)
    script_id, start = w.studio.script.id, time.perf_counter()
    w.close()
    assert time.perf_counter() - start < 2
    db = Database(paths.home() / "studio.db")
    saved = Scripts(db).load(script_id)
    db.close()
    assert saved.title == "Half done" and [b.text for b in saved.blocks][1] == "এর প্রায় ৬০% বাংলাদেশে।"


def test_ctrl_enter_works_right_after_the_last_letter(make, qtbot):
    w = make([""])
    e = edit(w, 0)
    e.setFocus()
    qtbot.keyClicks(e, "Hello")
    w.studio_page.generate()
    assert w.studio.bridge.busy
    qtbot.waitUntil(lambda: kinds(w) == ["ready"], timeout=4000)
