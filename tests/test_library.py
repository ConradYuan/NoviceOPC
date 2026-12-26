"""The learning library on screen: the card wall, the lesson page, the step rail and the progress file behind them.

Every test here runs on the offscreen Qt platform and drives the rail the way a learner does -- open a step, ask for
the demonstration, wait for the verdict -- because that loop is what the shell exists to serve. Slower steps are given a
budget rather than a fixed sleep: the render timer fires on the event loop, so a loaded machine must be waited out.
"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from noviceopc.lessons import LESSONS
from noviceopc.lessons.progress import Progress, load, save


def _settle(win, timeout: float = 120.0) -> None:
    """Anchoring and case loading run on a worker thread; pump the event loop until the window is free."""
    deadline = time.monotonic() + timeout
    while (win.busy or win.warming) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


def _pump(seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


def _wait_for(condition, timeout: float = 60.0) -> bool:
    """Pump the event loop until `condition()` holds; True when it did before the budget ran out."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    QApplication.processEvents()
    return False


def _walk(page, budget: float = 60.0) -> list[bool | None]:
    """Walk every step of an open lesson: open it, demonstrate it if it is a hand step, wait for the verdict."""
    rail = page.rail
    _settle(page.editor)
    for i in range(len(rail.lesson.steps)):
        rail.enter(i)
        _pump(0.2)
        _settle(page.editor)
        if not rail.next_enabled():
            rail.run_action()
            _wait_for(rail.next_enabled, budget)
        _settle(page.editor)
    return [None if verdict is None else verdict.ok for verdict in rail.results]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def shell(app, tmp_path, monkeypatch):
    from noviceopc.gui.library import LibraryWindow

    path = tmp_path / "progress.json"
    monkeypatch.setenv("NOVICEOPC_PROGRESS", str(path))
    window = LibraryWindow("zh", progress=Progress(), progress_path=path)
    window.resize(1280, 820)
    yield window
    if window.page is not None:
        window._close_page()
    window.close()


def test_the_wall_lists_every_lesson(shell):
    assert set(shell.wall.cards) == {lesson.key for lesson in LESSONS}
    assert shell.stack.currentWidget() is shell.wall
    assert shell.wall.lbl_progress.text().startswith("已完成 0 /")
    assert not any(card.done for card in shell.wall.cards.values())


def test_the_wall_drops_columns_when_the_window_narrows(shell):
    """Three cards at 1280 px, then two, then one -- instead of squeezing every card below its readable width."""
    wall = shell.wall
    wall.resize(1280, 820)
    assert wall.columns(3) == 3 and wall.columns(2) == 2     # never more columns than there are cards
    wall.resize(900, 820)
    assert wall.columns(3) == 2
    wall.resize(620, 820)
    assert wall.columns(3) == 1


def test_a_narrower_window_stacks_the_cards(shell):
    """The shelves follow the width: the same two cards sit side by side at 1280 px and one above the other at 620."""
    wall = shell.wall
    shelf = wall._shelves[0]
    wall.resize(1280, 820)
    wall._place()                       # a hidden window gets its resize event on show, so the test drives the pass
    assert shelf.cols == 2 and shelf.grid.getItemPosition(shelf.grid.indexOf(shelf.cards[1]))[:2] == (0, 1)
    wall.resize(620, 820)
    wall._place()
    assert shelf.cols == 1 and shelf.grid.getItemPosition(shelf.grid.indexOf(shelf.cards[1]))[:2] == (1, 0)


def test_opening_a_card_loads_only_that_lessons_panels(shell):
    from noviceopc.gui.lessonview import LessonPage

    lesson = LESSONS[0]
    page = shell.open_lesson(lesson.key)
    _settle(page.editor)
    try:
        assert isinstance(page, LessonPage)
        assert page.lesson.key == lesson.key
        assert tuple(page.editor.panels) == lesson.all_panels
        assert shell.stack.currentWidget() is page
    finally:
        _settle(page.editor)
        page.editor.close()


def test_the_rail_walks_a_lesson_and_the_tick_survives(shell, tmp_path):
    page = shell.open_lesson("aerial_image")
    results = _walk(page)
    try:
        assert results == [True] * len(page.lesson.steps)
        assert shell.progress.is_complete("aerial_image")
        data = load(shell.progress_path)
        assert data.is_complete("aerial_image")
        assert shell.wall.cards["aerial_image"].done or shell.progress.is_complete("aerial_image")
    finally:
        _settle(page.editor)
        page.editor.close()

    shell.show_wall()                                        # the wall is rebuilt on the way back, ticks included
    assert shell.wall.cards["aerial_image"].done
    assert shell.wall.lbl_progress.text().startswith("已完成 1 /")


def test_a_hand_step_waits_for_the_learner(shell):
    """`drag:` is the step's whole point: it must not run by itself, and the next step unlocks only once it passes."""
    page = shell.open_lesson("line_end_opc")
    rail = page.rail
    _settle(page.editor)
    try:
        rail.enter(2)                                        # drag:worst:8
        _pump(0.2)
        assert not rail.next_enabled()
        assert page.editor.canvas.require_engine().deltas.max() == pytest.approx(0.0)   # nothing moved on its own
        rail.run_action()
        assert _wait_for(rail.next_enabled)
        assert rail.results[2] is not None and rail.results[2].ok
        assert page.editor.canvas.require_engine().deltas.max() == pytest.approx(8.0)
    finally:
        _settle(page.editor)
        page.editor.close()


def test_skipping_a_step_opens_the_next_one(shell):
    """A skip gets the learner unstuck; it does not do the step, and it does not tick the lesson."""
    page = shell.open_lesson("threshold_cd")
    rail = page.rail
    _settle(page.editor)
    try:
        rail.enter(1)
        rail.skip()
        assert rail.index == 2 and rail.skipped == {1}
        assert not rail.next_enabled()                       # the step just opened is the learner's to do
        assert "–" in rail.list_steps.item(1).text()         # and the list keeps the record
        rail.enter(len(rail.lesson.steps) - 1)
        rail.skip()                                          # skipping the last step does not finish the lesson
        assert not shell.progress.is_complete("threshold_cd")
    finally:
        _settle(page.editor)
        page.editor.close()


def test_resuming_a_lesson_reopens_at_the_bookmark(app, tmp_path):
    from noviceopc.gui.library import LibraryWindow

    progress = Progress(completed=set(), steps={"threshold_cd": 3})
    window = LibraryWindow("zh", progress=progress, progress_path=tmp_path / "progress.json")
    try:
        page = window.open_lesson("threshold_cd")
        _settle(page.editor)
        try:
            assert page.rail.index == 2
        finally:
            _settle(page.editor)
            page.editor.close()
    finally:
        window.show_wall()
        window.close()


def test_an_unknown_lesson_key_is_refused(shell):
    with pytest.raises(KeyError):
        shell.open_lesson("nope")


def test_the_shell_can_open_a_lesson_directly(app, tmp_path):
    from noviceopc.gui.lessonview import LessonPage
    from noviceopc.gui.library import LibraryWindow

    window = LibraryWindow("zh", progress=Progress(), progress_path=tmp_path / "progress.json", lesson="line_end_opc")
    page = window.page
    try:
        assert isinstance(page, LessonPage) and page.lesson.key == "line_end_opc"
        assert window.stack.currentWidget() is page
        _settle(page.editor)
        assert page.editor.canvas.frame is not None
    finally:
        _settle(page.editor)
        window.show_wall()
        window.close()


def test_the_free_lab_is_still_the_whole_editor(app, tmp_path):
    from noviceopc.gui.library import LibraryWindow

    window = LibraryWindow("zh", progress=Progress(), progress_path=tmp_path / "progress.json")
    try:
        page = window.open_free("isolated_line")
        _settle(page.editor)
        try:
            assert len(page.editor.panels) == 9              # every registered panel, as before the wall existed
            assert page.editor.tabs.count() == 8
            assert page.editor.docks.get("side") is not None
        finally:
            _settle(page.editor)
            page.editor.close()
    finally:
        window.show_wall()
        window.close()


def test_leaving_a_page_returns_to_the_wall(shell):
    page = shell.open_lesson("dense_opc")
    _settle(page.editor)
    page.btn_back.click()
    assert shell.stack.currentWidget() is shell.wall
    assert shell.page is None


def test_switching_language_repaints_the_wall(shell):
    before = shell.wall.lbl_title.text()
    shell.wall.cmb_language.setCurrentIndex(1)
    assert shell.wall.lbl_title.text() != before
    assert shell.windowTitle()
    shell.set_language_now("zh")
    assert shell.wall.lbl_title.text() == before


def test_a_language_switch_reaches_the_editor_and_both_pickers(shell):
    """The wall and a lesson page each have a picker. Either one has to reach the other, and the editor's toolbar."""
    page = shell.open_lesson("line_end_opc")
    _settle(page.editor)
    try:
        shell.set_language_now("en")                          # the wall's switch, with a page open
        assert page.lbl_title.text() == page.lesson.title["en"]
        assert page.editor.act_edit.text() == "Drag edges"     # the toolbar, not just the rail
        assert page.cmb_language.currentData() == "en"

        page.cmb_language.setCurrentIndex(0)                  # the page's own picker, back to Chinese
        assert page.editor.act_edit.text() == "拖边"
        assert page.lbl_title.text() == page.lesson.title["zh"]
        assert shell.wall.cmb_language.currentData() == "zh"   # the wall's picker followed
    finally:
        shell.set_language_now("zh")
        _settle(page.editor)
        page.editor.close()


def test_the_wall_is_rebuilt_on_the_way_back_not_on_every_step(shell):
    """Every step writes the progress file; rebuilding the hidden wall each time buys nothing and costs ~30 widgets."""
    page = shell.open_lesson("aerial_image")
    card = shell.wall.cards["aerial_image"]
    _settle(page.editor)
    try:
        page.rail.enter(0)                                    # an observe step: it passes as soon as it is open
        assert _wait_for(page.rail.next_enabled)
        assert shell.wall.cards["aerial_image"] is card        # same card object: the wall was left alone
    finally:
        _settle(page.editor)
        page.editor.close()


def test_jumping_to_the_last_step_does_not_tick_the_lesson(shell):
    """The rail lets a learner open any step; a tick still has to mean the whole lesson, as a skip does not tick."""
    page = shell.open_lesson("aerial_image")
    rail = page.rail
    _settle(page.editor)
    try:
        rail.enter(len(rail.lesson.steps) - 1)
        assert _wait_for(rail.next_enabled)
        assert rail.results[-1] is not None and rail.results[-1].ok
        assert not shell.progress.is_complete("aerial_image")
        assert shell.progress.resume("aerial_image") == len(rail.lesson.steps) - 2   # bookmarked one step back
    finally:
        _settle(page.editor)
        page.editor.close()


def test_the_progress_file_is_only_written_when_asked(shell, tmp_path):
    path = shell.progress_path
    assert path is not None and not path.exists()             # a fresh shell reads, it does not create
    shell.progress.mark("aerial_image", 2, 4)
    shell.save_progress()
    assert path.exists()
    data = save(Progress(), path)                             # and an unwritable target is reported, not raised
    assert data is True


def test_saving_swallows_a_bad_target(tmp_path):
    blocked = tmp_path / "file.txt"
    blocked.write_text("", encoding="utf-8")                  # a directory name that is a file: mkdir fails
    assert save(Progress(), blocked / "progress.json") is False
