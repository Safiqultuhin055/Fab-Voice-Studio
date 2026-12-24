from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

LINES = ["তাহার সেবা প্রদান করা হবে।", "😀 সভা অনুষ্ঠিত হবে। তারা কোথায় গেল।", "সব ঠিক আছে।"]


def open_helper(make, lines=LINES):
    w = make(lines)
    side = w.studio_page.side
    side.tabs.buttons["helper"].click()
    return w, side, side.helper


def heads(helper):
    return [c.head.text() for c in helper.cards]


def test_suggestions_are_listed_used_and_undone(make, qtbot):
    w, side, h = open_helper(make)
    s = w.studio.script
    assert heads(h) == ["তাহার → তার", "প্রদান করা → দেওয়া", "অনুষ্ঠিত হবে → হবে", "…তারা কোথায় গেল?"]
    assert side.tabs.buttons["helper"].text() == "Helper 4" and h.total.text() == "4 suggestions" and h.all.text() == "Use all 4"
    qtbot.mouseClick(h.cards[1].use, Qt.MouseButton.LeftButton)
    assert s.blocks[0].text == "তাহার সেবা দেওয়া হবে।" == w.studio_page.views[s.blocks[0].id].edit.toPlainText()
    assert len(h.cards) == 3
    w._undo("undo")
    assert w.studio.script.blocks[0].text == LINES[0] and len(h.cards) == 4
    h.all.click()
    assert [b.text for b in w.studio.script.blocks] == ["তার সেবা দেওয়া হবে।", "😀 সভা হবে। তারা কোথায় গেল?", LINES[2]]
    assert not h.cards and h.empty.isVisible() and "Nothing to change" in h.empty.text() and w.toast.isVisible()
    assert side.tabs.buttons["helper"].text() == "Helper"
    next(b for b in w.toast.findChildren(QPushButton)).click()  # one step takes all of them back
    assert [b.text for b in w.studio.script.blocks] == LINES and len(h.cards) == 4


def test_the_space_key_walks_through_the_list(make, qtbot):
    w, _, h = open_helper(make)
    h.cards[0].use.setFocus()
    for left in (3, 2, 1, 0):
        qtbot.keyClick(w.focusWidget(), Qt.Key.Key_Space)
        qtbot.wait(450)  # longer than the pause before the list is drawn again
        assert len(h.cards) == left and (not left or w.focusWidget() is h.cards[0].use)


def test_skipped_suggestions_stay_away(make, qtbot):
    w, _, h = open_helper(make)
    h.cards[0].skip.click()
    assert heads(h)[0] == "প্রদান করা → দেওয়া" and len(h.cards) == 3
    block = w.studio.script.blocks[0]
    w.studio.set_text(block.id, block.text + " আজ বৃষ্টি হবে।")  # an edit elsewhere does not bring it back
    h.sync()
    assert heads(h)[0] == "প্রদান করা → দেওয়া"
    w.studio.save()
    saved = w.ctx.scripts.load(w.studio.script.id)
    assert saved.skipped == w.studio.script.skipped and len(saved.skipped) == 1
    w.studio.open(saved)
    assert len(h.cards) == 3
    h.cards[0].skip.click()
    w._undo("undo")
    assert len(h.cards) == 3


def test_show_selects_the_words_in_the_script(make, qtbot):
    w, _, h = open_helper(make)
    h.cards[2].see.click()
    edit = w.studio_page.views[w.studio.script.blocks[1].id].edit
    assert edit.textCursor().selectedText() == "অনুষ্ঠিত হবে"  # an emoji before it does not shift the place


def test_typing_updates_the_list_and_long_sentences_have_no_use_button(make, qtbot):
    w, _side, h = open_helper(make, ["সব ঠিক আছে।"])
    assert not h.cards
    edit = w.studio_page.views[w.studio.script.blocks[0].id].edit
    edit.setPlainText(
        "বাজারে আজ আম, জাম, কাঁঠাল, লিচু, পেঁপে, কলা, আনারস, পেয়ারা, তরমুজ, বাঙ্গি, লেবু, কমলা, আঙুর, আপেল, ডালিম, নারকেল, তাল, বেল, খেজুর আছে।"
    )
    qtbot.waitUntil(lambda: len(h.cards) == 1, timeout=2000)
    card = h.cards[0]
    assert "Long sentence, 22 words" in card.kind.text() and card.use.isHidden() and h.all.isHidden()
    card.see.click()
    assert edit.textCursor().selectedText().startswith("বাজারে") and edit.textCursor().selectedText().endswith("আছে")


def test_a_suggestion_for_old_text_is_not_used(make, qtbot):
    w, _, h = open_helper(make)
    card, block = h.cards[0], w.studio.script.blocks[0]
    w.studio.set_text(block.id, "নতুন কথা।")
    card.use.click()
    assert w.studio.script.blocks[0].text == "নতুন কথা।"


def test_helper_is_for_bangla_only(make, qtbot):
    w, side, _ = open_helper(make)
    w.studio.switch("en")
    assert side.tabs.buttons["helper"].isHidden() and side.stack.currentIndex() == 0 and side.tabs.buttons["voice"].isChecked()
    w.studio.switch("bn")
    assert not side.tabs.buttons["helper"].isHidden() and side.tabs.buttons["helper"].text() == "Helper 4"


def test_a_long_script_draws_a_limited_number_of_cards(make, qtbot):
    _w, _, h = open_helper(make, ["তাহার বই তাহাদের কাছে।"] * 40)
    assert len(h.cards) == 30 and h.more.text() == "50 more below these" and h.total.text() == "80 suggestions"
    h.cards[0].use.click()
    assert len(h.cards) == 30 and h.more.text() == "49 more below these"
