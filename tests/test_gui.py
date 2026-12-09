"""GUI smoke tests on the offscreen Qt platform: window, drag, guide actions, language switch."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.layout import Library
from noviceopc.preview import drag_delta, fragment_segments


def _settle(win, timeout: float = 120.0) -> None:
    """Case loading and anchor prewarming run on a worker thread; pump the event loop until both are done."""
    deadline = time.monotonic() + timeout
    while (win.busy or win.warming) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def win(app):
    from noviceopc.gui.mainwindow import MainWindow
    w = MainWindow("isolated_line", "zh")
    w.resize(1400, 860)
    _settle(w)
    yield w
    _settle(w)                  # leave the thread pool idle, so no worker outlives the QApplication
    w.close()


def _press(canvas, x, y, button=Qt.LeftButton, kind="MouseButtonPress"):
    pos = QPointF(x, y)
    ev = QMouseEvent(getattr(QMouseEvent.Type, kind), pos, pos, button, button, Qt.NoModifier)
    getattr(canvas, "mousePressEvent" if kind == "MouseButtonPress" else "mouseMoveEvent")(ev)


def _grab_point(win, index):
    seg = win.canvas.view.to_screen(fragment_segments(win.canvas.engine.fl, win.canvas.engine.deltas))
    return seg[index].mean(axis=0)


def test_window_renders_the_case(win):
    assert win.canvas.frame is not None
    assert win.canvas.frame.aerial.shape == win.canvas.engine.grid.shape
    assert win.canvas.contours, "no printed contour was extracted"
    assert "EPE" in win.lbl_epe.text()


def test_drag_moves_the_picked_fragment(win):
    canvas, eng = win.canvas, win.canvas.engine
    idx = int(np.argmax(np.abs(canvas.frame.epe)))
    x, y = _grab_point(win, idx)
    _press(canvas, x, y)
    assert canvas.selected == idx
    normal = eng.fl.normals()[idx]
    screen_dir = canvas.view.to_screen(normal + np.zeros(2)) - canvas.view.to_screen(np.zeros(2))
    screen_dir = screen_dir / np.hypot(*screen_dir)
    grab = np.array([x, y])
    cursor = grab + 12.0 * screen_dir
    _press(canvas, cursor[0], cursor[1], kind="MouseMove")
    canvas.render_now()
    expected = float(np.clip(drag_delta(canvas.view, normal, grab, cursor), -80.0, 80.0))
    assert eng.deltas[idx] == pytest.approx(expected)
    assert abs(expected) > 1.0


def test_arrow_key_nudge_and_reset(win):
    canvas, eng = win.canvas, win.canvas.engine
    idx = int(np.argmax(np.abs(canvas.frame.epe)))
    canvas.selected = idx
    eng.set_delta(idx, 0.0)
    canvas.nudge(1.0, 0.0, 5.0)
    canvas.render_now()
    assert eng.deltas[idx] != 0.0
    win.reset_corrections()
    canvas.render_now()
    assert np.allclose(eng.deltas, 0.0)


def test_auto_step_reduces_the_epe(win):
    canvas = win.canvas
    canvas.render_now()
    before = float(np.sqrt(np.mean(canvas.frame.epe ** 2)))
    for _ in range(3):
        win.auto_step()
        canvas.render_now()
    after = float(np.sqrt(np.mean(canvas.frame.epe ** 2)))
    assert after < before


def test_draw_tool_adds_a_rectangle(win):
    canvas, eng = win.canvas, win.canvas.engine
    n_before = len(eng.target)
    canvas.add_rectangle(200.0, -100.0, 320.0, 100.0)
    assert len(eng.target) == n_before + 1
    assert canvas.frame is not None and canvas.frame.mask


def test_guide_actions_run(win):
    for step in range(6):
        win.guide.goto(step)
        win.guide.btn_do.click()
        _settle(win)
    assert win.case is not None


def test_language_switch_retranslates(win):
    assert win.act_edit.text() == "拖边"
    win.cmb_language.setCurrentIndex(1)
    assert win.act_edit.text() == "Drag edges"
    assert "interactive" in win.windowTitle()


def test_switching_case_announces_the_load_and_then_shows_it(win):
    win.load_case("dense_lines")
    assert win.busy and win.progress.isVisibleTo(win)
    assert "密集线" in win.canvas.busy_text
    assert not win.cases.btn_load.isEnabled()          # a second click cannot start a competing load
    _settle(win)
    assert win.case.key == "dense_lines"
    assert win.progress.isHidden() and win.canvas.busy_text is None
    assert win.cases.btn_load.isEnabled()
    assert win.canvas.contours


def test_switching_case_and_quality(win):
    win.load_case("contact")
    _settle(win)
    assert win.canvas.engine.pm.tone == "dark_field"
    assert win.canvas.contours
    win.cmb_quality.setCurrentIndex(0)          # draft
    win.canvas.render_now()
    assert win.canvas.engine.quality.name == "draft"


def test_a_load_in_flight_is_not_interrupted_by_another_request(win):
    win.load_case("line_end")
    win.load_case("t_junction")                  # ignored: the first one is still on the worker
    _settle(win)
    assert win.case.key == "line_end"


def test_choosing_a_node_re_prints_the_layout_with_that_node(win):
    from noviceopc.process import node_by_key
    node = node_by_key("node_500")
    win.params.cmb_node.setCurrentIndex(win.params.cmb_node.findData("node_500"))
    assert win.busy and "500 nm" in win.canvas.busy_text
    _settle(win)
    eng = win.canvas.engine
    assert eng.imager.wavelength == 436.0 and eng.grid.pixel == 48.0
    assert win.params.sp_wavelength.value() == 436.0 and win.params.sp_n_image.value() == 1.0
    assert win.params.cmb_node.currentData() == "node_500"
    assert win.params.lbl_pitch.text() == f"{node.optics.cutoff_pitch:.1f}"
    assert win.canvas.frame is not None
    assert not win.canvas.contours          # g-line cannot resolve the 90 nm line of the case: that is the lesson


def test_editing_the_optics_by_hand_drops_the_node_preset(win):
    win.params.cmb_node.setCurrentIndex(win.params.cmb_node.findData("node_22"))
    _settle(win)
    assert win.params.cmb_node.currentData() == "node_22"
    assert win.canvas.contours
    win.params.sp_na.setValue(win.params.sp_na.value() + 0.01)
    assert win.params.cmb_node.currentData() == "custom"
    assert win.canvas.engine.imager.na == pytest.approx(win.params.sp_na.value())


def _write_gds(path, layers):
    """A one-cell GDS with `n` 90 nm lines on each (layer, datatype)."""
    lib = Library("TEST")
    cell = lib.new_cell("TOP")
    for layer, datatype, n in layers:
        for i in range(n):
            x = -300.0 + i * 150.0
            cell.add(rectangle(x, -300.0, x + 90.0, 300.0, layer=layer, datatype=datatype))
    lib.write_gds(str(path))
    return str(path)


def test_importing_a_multi_layer_gds_asks_which_layer_is_the_main_pattern(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    from noviceopc.gui import mainwindow as mw

    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    asked = []

    def pick(_parent, _title, _label, items, _current, _editable):
        asked.append(list(items))
        return items[1], True          # the second entry, not the busiest layer

    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (path, "")))
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(pick))
    win.open_gds()

    assert len(asked) == 1 and len(asked[0]) == 2
    assert sorted({p.key for p in win.canvas.engine.target}) == [(2, 0)]


def test_importing_a_single_layer_gds_does_not_ask(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    from noviceopc.gui import mainwindow as mw

    path = _write_gds(tmp_path / "one.gds", [(7, 3, 3)])
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (path, "")))
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: pytest.fail("asked for a layer")))
    win.open_gds()

    assert sorted({p.key for p in win.canvas.engine.target}) == [(7, 3)]


def test_cancelling_the_layer_prompt_keeps_the_layout(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    from noviceopc.gui import mainwindow as mw

    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    before = list(win.canvas.engine.target)
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (path, "")))
    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(lambda *a, **k: ("", False)))
    win.open_gds()

    assert len(win.canvas.engine.target) == len(before)
