from __future__ import annotations

from fab_voice_studio.domain.models import EngineUnavailable, TryAgain


def kinds(w):
    return [w.studio.status(b).kind for b in w.studio.script.blocks]


def finish(w, qtbot):
    qtbot.waitUntil(lambda: not w.studio.bridge.busy, timeout=8000)


def test_progress_climbs_to_100_and_goes_away(make, qtbot):
    w = make(delay=0.4)
    page, seen, own = w.studio_page, [], []
    second = page.views[w.studio.script.blocks[1].id]

    def note(_):
        if w.studio.progress:
            seen.append((w.studio.progress.percent, w.studio.progress.stage, page.doing.text()))
            own.append(second.state.text())

    w.studio.progressed.connect(note)
    assert not page.run.isVisible()
    page.generate()
    assert page.run.isVisible() and page.percent.text() == "0%"
    qtbot.waitUntil(lambda: w.player.playing, timeout=9000)
    numbers = [n for n, *_ in seen]
    assert numbers == sorted(numbers) and numbers[-1] == 100 and len(set(numbers)) > 10
    assert all(stage != "done" for n, stage, _ in seen if n < 100) and seen[-1][1] == "done"
    assert any("1 of 3 paragraphs ready" in text for *_, text in seen) and any("Joining" in text for *_, text in seen)
    assert any(t.startswith("Generating ") and t not in ("Generating 0%", "Generating 100%") for t in own)
    qtbot.waitUntil(lambda: not page.run.isVisible(), timeout=3000)


def test_one_paragraph_still_shows_steps_in_between(make, qtbot):
    w = make(["একটি মাত্র অনুচ্ছেদ।"], delay=0.4)
    seen = []
    w.studio.progressed.connect(lambda _: w.studio.progress and seen.append(w.studio.progress.percent))
    w.studio_page.generate()
    qtbot.waitUntil(lambda: w.player.playing, timeout=6000)
    assert len({n for n in seen if 0 < n < 80}) >= 5 and seen[-1] == 100


def test_paragraphs_not_started_yet_say_waiting(make, qtbot):
    w = make([f"অনুচ্ছেদ {n} এখানে।" for n in range(6)], delay=0.3)
    w.studio_page.generate()
    qtbot.waitUntil(lambda: "making" in kinds(w), timeout=3000)
    assert kinds(w)[-1] == "queued"
    w.studio_page.generate()
    finish(w, qtbot)
    assert "queued" not in kinds(w) and not w.studio_page.run.isVisible()


def test_progress_goes_away_when_the_engine_is_down(make, qtbot):
    w = make()
    w.ctx.generator.waits = (0,)
    w.ctx.engines["edge"].error = EngineUnavailable("No internet connection.")
    w.studio_page.generate()
    finish(w, qtbot)
    assert w.studio.progress is None and not w.studio_page.run.isVisible() and w.studio_page.note.isVisible()


def test_a_dropped_request_says_it_is_tried_again(make, qtbot):
    w = make(["একটি মাত্র অনুচ্ছেদ।"], delay=0.1)
    w.ctx.generator.waits = (0.15, 0.15, 0.15)
    w.ctx.engines["edge"].error = lambda request, n: TryAgain("dropped") if n < 3 else None
    page, seen = w.studio_page, []
    view = page.views[w.studio.script.blocks[0].id]
    w.studio.progressed.connect(lambda _: seen.append((page.doing.text(), view.state.text())))
    page.generate()
    qtbot.waitUntil(lambda: w.player.playing, timeout=8000)
    assert ("Edge dropped the request. Trying again, 2 of 4", "Trying again, 2 of 4") in seen
    assert ("Edge dropped the request. Trying again, 3 of 4", "Trying again, 3 of 4") in seen
    assert "Trying" not in seen[-1][0] and page.percent.text() == "100%"
