"""GUI smoke tests on the offscreen Qt platform: window, drag, guide actions, language switch."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from noviceopc.preview import drag_delta, fragment_segments


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def win(app):
    from noviceopc.gui.mainwindow import MainWindow
    w = MainWindow("isolated_line", "zh")
    w.resize(1400, 860)
    yield w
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
        win._goto_step(step)
        win.btn_do.click()
    assert win.case is not None


def test_language_switch_retranslates(win):
    assert win.act_edit.text() == "拖边"
    win.cmb_language.setCurrentIndex(1)
    assert win.act_edit.text() == "Drag edges"
    assert "interactive" in win.windowTitle()


def test_switching_case_and_quality(win):
    win.load_case("contact")
    assert win.canvas.engine.pm.tone == "dark_field"
    assert win.canvas.contours
    win.cmb_quality.setCurrentIndex(0)          # draft
    win.canvas.render_now()
    assert win.canvas.engine.quality.name == "draft"
