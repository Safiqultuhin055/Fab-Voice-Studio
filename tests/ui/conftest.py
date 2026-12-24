from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent

from fab_voice_studio.context import Context
from fab_voice_studio.domain.documents import Block, new_id
from fab_voice_studio.ui.main_window import MainWindow
from fab_voice_studio.ui.theme import theme
from fakes import engines

LINES = ["ভোরের আলো ফোটার আগেই জেগে ওঠে সুন্দরবন।", "এর প্রায় ৬০% বাংলাদেশে।", "১৯৯৭ সালে স্বীকৃতি আসে।"]


@pytest.fixture(scope="session")
def styled(qapp):
    theme.start(qapp, "light")
    return qapp


@pytest.fixture
def recycled():
    return []


@pytest.fixture
def make(qtbot, styled, recycled):
    """Builds the real window on small engines that make real audio files."""
    windows = []

    def build(lines=LINES, **edge) -> MainWindow:
        def recycle(path):
            recycled.append(path)
            path.unlink()

        ctx = Context(recycle, engines(**edge))
        ctx.settings.told_about = ["edge"]
        if lines:
            s = ctx.new_script("bn", "সুন্দরবন", [Block(new_id(), t, pause_ms=300) for t in lines])
            ctx.settings.open_scripts["bn"] = s.id
        w = MainWindow(ctx)
        w.player.mute()
        w.show()
        qtbot.waitExposed(w)
        windows.append(w)
        return w

    yield build
    for w in windows:
        w.close()
        w.deleteLater()
    styled.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def generated(make, qtbot):
    w = make()
    w.studio_page.generate()
    qtbot.waitUntil(lambda: w.player.track is not None and not w.studio.bridge.busy, timeout=8000)
    qtbot.waitUntil(lambda: w.player.playing, timeout=4000)
    w.player.pause()
    return w
