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


def _pump(seconds: float) -> None:
    """Let queued work and timers (the render timer, the delayed re-anchor) run for `seconds`."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)


def _wait_for(condition, timeout: float = 15.0) -> bool:
    """Pump the event loop until `condition()` holds, or `timeout` seconds pass; True when it did.

    A settle timer fires on the event loop, not on the wall clock: on a loaded CI runner a fixed `_pump` can return
    before the timer event was delivered, so waits for a visible effect poll the effect instead of the duration."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.01)
    QApplication.processEvents()
    return bool(condition())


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
    assert win.act_auto.text() == "自动修正一步" and win.act_auto.iconText() == "自动一步"   # menu keeps the phrase
    assert win.lbl_frame.text().startswith("帧 ")
    win.cmb_language.setCurrentIndex(1)
    assert win.act_edit.text() == "Drag edges"
    assert "interactive" in win.windowTitle()
    assert win.act_auto.iconText() == "Auto step"                    # the toolbar's short name, so Auto OPC still fits
    assert win.lbl_frame.text().startswith("frame ")                 # a read-out no new frame writes follows too


def test_a_language_switch_retranslates_the_history_labels(win):
    """The action column used to keep the words it was built with: one Chinese row in an English table."""
    table = win.history_panel.table
    assert table.item(0, 1).text() == win.case.title["zh"] == "孤立线"
    win.cmb_language.setCurrentIndex(1)
    assert table.item(0, 1).text() == "Isolated line"                # rendered from the title, not stored as text
    assert table.horizontalHeaderItem(1).text() == "action"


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


def _open(win, monkeypatch, path):
    from noviceopc.gui import mainwindow as mw
    monkeypatch.setattr(mw.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (path, "")))
    win.open_gds()


def _tick(win, key, column, on):
    """Set the Visible (3) or Simulate (4) checkbox of a layer row, the way a click would."""
    row = win.layers._keys.index(key)
    item = win.layers.table.item(row, column)
    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def test_importing_a_gds_shows_every_layer_and_simulates_the_busiest(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)

    assert set(win.polygons) == {(1, 0), (2, 0)}
    assert win.visible == {(1, 0), (2, 0)}                     # everything is drawn
    assert win.simulated == {(1, 0)}                           # the busiest layer prints
    assert sorted({p.key for p in win.canvas.engine.target}) == [(1, 0)]
    assert win.layers.table.rowCount() == 2
    assert win.tabs.currentIndex() == 3                         # the Layers tab is where to change this


def test_a_second_layer_can_be_added_to_the_simulation(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)
    _tick(win, (2, 0), 4, True)

    assert win.simulated == {(1, 0), (2, 0)}
    assert sorted({p.key for p in win.canvas.engine.target}) == [(1, 0), (2, 0)]
    assert len(win.canvas.engine.target) == 6
    assert win.canvas.contours


def test_hiding_a_layer_stops_drawing_it_but_keeps_it_simulated(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)
    _tick(win, (2, 0), 4, True)
    n_frags = len(win.canvas.engine.fl.frags)

    _tick(win, (2, 0), 3, False)
    assert win.visible == {(1, 0)}
    assert win.simulated == {(1, 0), (2, 0)}                   # still printed, just not drawn
    assert len(win.canvas.engine.fl.frags) == n_frags
    assert win.canvas._drawn_frags().sum() < n_frags


def test_unticking_the_last_simulated_layer_is_refused(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "one.gds", [(7, 3, 3)])
    _open(win, monkeypatch, path)
    before = list(win.canvas.engine.target)

    _tick(win, (7, 3), 4, False)
    assert win.simulated == {(7, 3)}                            # the tick was put back
    assert len(win.canvas.engine.target) == len(before)
    assert win.layers.simulated() == {(7, 3)}


def test_the_draw_tool_puts_the_rectangle_on_a_simulated_layer(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)
    before = len(win.canvas.engine.target)

    win.canvas.add_rectangle(200.0, -100.0, 320.0, 100.0)

    assert len(win.canvas.engine.target) == before + 1
    assert win.canvas.engine.target[-1].key == (1, 0)
    assert len(win.polygons[(1, 0)]) == 5
    assert len(win.polygons[(2, 0)]) == 2                       # the reference layer is untouched


def test_export_view_writes_what_is_on_screen(win, tmp_path, monkeypatch):
    from PySide6.QtGui import QImage

    from noviceopc.gui import mainwindow as mw
    path = tmp_path / "view.png"
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(path), "")))

    win.export_view()

    assert win.act_export.text()                        # retranslate gave it a label
    assert path.exists() and path.stat().st_size > 0
    image = QImage(str(path))
    assert not image.isNull() and image.width() > 0 and image.height() > 0
    assert "view.png" in win.statusBar().currentMessage()


def test_export_view_is_a_no_op_when_the_dialog_is_cancelled(win, tmp_path, monkeypatch):
    from noviceopc.gui import mainwindow as mw
    monkeypatch.setattr(mw.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: ("", "")))

    win.export_view()

    assert not list(tmp_path.iterdir())


def test_process_window_tab_scans_and_draws(win):
    panel = win.process_window
    assert win.tabs.count() == 8
    assert panel.recipe is not None and panel.target           # the window knows what is on screen

    panel.sp_span.setValue(25.0)
    panel.sp_steps.setValue(3)
    panel.sp_dose.setValue(4.0)
    panel.sp_dose_steps.setValue(3)
    panel.run_scan()
    assert panel.busy
    deadline = time.monotonic() + 120.0
    while panel.busy and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()

    assert not panel.busy
    assert panel.scan is not None and panel.mef is not None
    assert panel.view.scan is panel.scan
    assert not panel.txt.isHidden()                              # the numbers appear with the curves, not before
    report = panel.txt.toPlainText()
    assert "MEEF" in report and "DOF" in report.upper() or "焦深" in report
    assert panel.view.grab().width() > 0                       # the curves painted without a crash


def test_result_layers_switch_target_mask_and_contour(win):
    """The three products of one simulation are separate display layers; the mask owns the drag handles."""
    panel, canvas = win.layers, win.canvas
    assert (canvas.show_target, canvas.show_mask, canvas.show_contour) == (True, True, True)
    assert canvas._drawn_frags().any()

    panel.chk_contour.setChecked(False)
    assert not canvas.show_contour and canvas.show_mask      # switches are independent

    panel.chk_mask.setChecked(False)
    assert not canvas.show_mask
    assert not canvas._drawn_frags().any()                   # no handles on a hidden mask: nothing to grab

    panel.chk_target.setChecked(False)
    assert not canvas.show_target

    panel.chk_mask.setChecked(True)
    assert canvas._drawn_frags().any()
    assert canvas.grab().width() > 0                         # painting survives every combination

    panel.chk_target.setChecked(True)
    panel.chk_contour.setChecked(True)
    assert panel.result_layers() == (True, True, True)


def test_chart_ticks_and_legend_fit_the_plot():
    """The chart places numbers by hand, so the helpers that do it are worth pinning down."""
    from noviceopc.gui.panels.window import _legend_rows, _nice_ticks

    for lo, hi in ((-75.0, 75.0), (86.8, 106.0), (0.9, 1.1), (95.0, 105.0)):
        ticks = _nice_ticks(lo, hi, 3)
        assert len(ticks) >= 2
        assert all(lo - 1e-9 <= tick <= hi + 1e-9 for tick in ticks)
        assert all(b > a for a, b in zip(ticks, ticks[1:], strict=False))

    for height in (120.0, 260.0, 500.0):
        for count in (3, 7, 9, 21):
            step, shown = _legend_rows(height, count)
            assert step >= 14.0                                     # readable rows
            assert 1 <= shown <= count
            assert shown * step <= height + 1e-9                     # and they stay inside the plot


def test_window_chart_draws_a_gap_as_a_gap(win):
    """Two good defocuses with a dead one between them: the chart must not paint one ribbon across the hole."""
    from noviceopc.preview import Point, Probe, Scan, Spec

    spec = Spec(100.0, 5.0)                                   # 95..105 nm
    doses = (0.98, 1.0, 1.02)
    good = [(d, 100.0 - 50.0 * (d - 1.0)) for d in doses]     # in spec at both outer defocuses
    points = tuple(Point(d, -50.0, cd) for d, cd in good) + tuple(Point(d, 0.0, 90.0) for d in doses) \
        + tuple(Point(d, 50.0, cd) for d, cd in good)
    result = Scan(Probe(0.0, 0.0), doses, (-50.0, 0.0, 50.0), points, 90.0, spec, "clear_field")

    blocks = result.window().blocks
    assert len(blocks) == 2 and all(len(block) == 1 for block in blocks)

    win.process_window.view.set_scan(result)
    assert win.process_window.view.grab().width() > 0        # both blocks painted, nothing thrown


# ---------------------------------------------------------------------------------------- display details
def test_the_window_tab_shows_no_empty_numbers_before_a_scan(win):
    """The metrics view used to sit under the plot as an empty box until the first scan: nothing in it, 172 px tall."""
    panel = win.process_window
    assert panel.scan is None
    assert panel.txt.isHidden()


def test_a_canvas_caption_never_leaves_the_picture(win):
    """The selected fragment's readout is drawn beside its edge, and that edge can sit at the border of the canvas."""
    canvas = win.canvas
    canvas.resize(400, 280)
    metrics = canvas.fontMetrics()
    for at in (QPointF(-50.0, -50.0), QPointF(4000.0, 4000.0), QPointF(380.0, 270.0), QPointF(10.0, 10.0)):
        box = canvas._label_box(metrics, "+0.0 nm  EPE -13.92 nm", at)
        assert canvas.rect().contains(box.toRect())


def test_the_quality_box_fits_its_widest_item(win):
    """The default size policy sized the box for the item shown first, so English "Standard" came out as "Stanc"."""
    for lang in ("zh", "en"):
        win.cmb_language.setCurrentIndex(win.cmb_language.findData(lang))
        QApplication.processEvents()
        widest = max(win.cmb_quality.fontMetrics().horizontalAdvance(win.cmb_quality.itemText(i))
                     for i in range(win.cmb_quality.count()))
        assert win.cmb_quality.sizeHint().width() > widest
    win.cmb_language.setCurrentIndex(win.cmb_language.findData("zh"))


# ---------------------------------------------------------------------------------------- the panel registry
def test_the_window_builds_exactly_what_the_registry_lists(win):
    from noviceopc.gui.panels import BOTTOM, PANELS

    assert set(win.panels) == {spec.key for spec in PANELS}
    assert win.tabs.count() == sum(1 for spec in PANELS if spec.area != BOTTOM)
    assert win.inspector in win.docks["inspector"].findChildren(type(win.inspector))
    assert win.docks["inspector"].widget() is win.inspector


def test_a_new_panel_only_needs_a_registry_entry(app, monkeypatch):
    """The point of the registry: a view that can retranslate itself appears as a tab without touching the window."""
    from PySide6.QtWidgets import QLabel

    from noviceopc.gui import mainwindow as mw
    from noviceopc.gui.panels import BOTTOM, PANELS, PanelSpec

    class Extra(QLabel):
        def retranslate(self) -> None:
            self.setText("extra")

    monkeypatch.setattr(mw, "PANELS", PANELS + (PanelSpec("extra", "tab.glossary", Extra),))
    w = mw.MainWindow("isolated_line", "zh")
    try:
        _settle(w)
        assert w.tabs.count() == sum(1 for spec in PANELS if spec.area != BOTTOM) + 1
        assert isinstance(w.panels["extra"], Extra)
        assert w.panels["extra"].text() == "extra"
    finally:
        w.close()


# ---------------------------------------------------------------------------------------- the inspector
def test_the_inspector_explains_the_selected_fragment(win):
    canvas, panel = win.canvas, win.inspector
    win.select_worst()
    i = canvas.selected
    assert i is not None
    assert panel.profile is not None
    assert panel.profile.epe_nm == pytest.approx(float(canvas.frame.epe[i]), abs=1e-6)   # same number as the canvas
    assert f"#{i}" in panel.lbl_title.text()
    report = panel.txt.toPlainText()
    assert "EPE" in report and "nm" in report
    assert len(report.splitlines()) >= 3            # facts and a sentence of cause plus remedy, not an empty box
    assert panel.view.grab().width() > 0                            # the cut painted without a crash
    assert panel.histogram.grab().width() > 0


def test_the_inspector_shows_the_whole_layout_when_nothing_is_selected(win):
    canvas, panel = win.canvas, win.inspector
    canvas.selected = None
    canvas.selectionChanged.emit(None)
    assert panel.profile is None
    assert str(len(canvas.frame.epe)) in panel.txt.toPlainText()    # the summary counts every fragment
    assert panel.txt.toPlainText()


def test_a_term_link_opens_the_glossary_at_that_term(win):
    from PySide6.QtCore import QUrl

    from noviceopc.gui.content import term_index

    win.inspector.txt.anchorClicked.emit(QUrl("term:epe"))
    assert win.tabs.currentWidget() is win.glossary
    assert win.glossary.currentRow() == term_index("epe")


def test_the_inspector_stays_on_screen_when_the_window_is_short(win):
    """The dock under the canvas used to be the first thing Qt hid when the window got short: the side panels claimed
    a minimum height that the window could not meet. Every panel now has a small minimum, so the window clamps instead
    and the inspector keeps its room."""
    win.show()
    _settle(win)
    for height in (900, 760, 640):
        win.resize(1400, height)
        for _ in range(3):
            QApplication.processEvents()
        dock = win.docks["inspector"]
        assert dock.isVisible(), f"the inspector was hidden at 1400x{height}"
        assert win.inspector.txt.height() > 40, "the explanation was squeezed away"
    win.select_worst()
    QApplication.processEvents()
    assert not win.inspector.txt.verticalScrollBar().isVisible()    # the sentence fits without scrolling


# ---------------------------------------------------------------------------------------- history and comparison
def test_every_finished_correction_is_a_step_that_can_be_undone(win):
    canvas, eng = win.canvas, win.canvas.engine
    win.reset_corrections()
    assert len(win.history) == 1                                    # the reset left the mask where it already was
    win.auto_step()
    win.auto_step()
    assert len(win.history) == 3 and win.history.index == 2
    assert win.history.entries[-1].epe_rms < win.history.entries[0].epe_rms

    step1 = win.history.entries[1].deltas
    win.undo()
    canvas.render_now()
    assert win.history.index == 1
    assert np.allclose(eng.deltas, step1)
    win.redo()
    canvas.render_now()
    assert win.history.index == 2
    assert np.allclose(eng.deltas, win.history.entries[2].deltas)


def test_comparing_a_step_outlines_its_mask_on_the_canvas(win):
    eng = win.canvas.engine
    win.reset_corrections()
    win.auto_step()
    assert not win.canvas.ghost

    win.set_ghost(0)
    assert win._ghost_index == 0
    assert len(win.canvas.ghost) == len(eng.fl.build(win.history.entries[0].deltas.tolist()))
    assert win.canvas.grab().width() > 0                            # the outline painted
    assert "0" in win.history_panel.lbl_ghost.text()

    win.set_ghost(None)
    assert win._ghost_index is None and not win.canvas.ghost


def test_a_new_layout_starts_a_new_history(win):
    win.auto_step()
    assert len(win.history) > 1
    win.load_case("contact")
    _settle(win)
    assert len(win.history) == 1 and win.history.index == 0
    assert not win.canvas.ghost and win._ghost_index is None


# ---------------------------------------------------------------------------------------- plot <-> canvas
def test_clicking_a_scanned_point_prints_the_canvas_at_that_defocus(win):
    from noviceopc.preview import Point, Probe, Scan, Spec

    view = win.process_window.view
    doses = (0.98, 1.0, 1.02)
    points = tuple(Point(d, z, 100.0 - 20.0 * (d - 1.0)) for z in (-50.0, 0.0, 50.0) for d in doses)
    view.set_scan(Scan(Probe(0.0, 0.0), doses, (-50.0, 0.0, 50.0), points, 90.0, Spec(100.0, 5.0), "clear_field"))
    view.grab()                                                     # painting is what records the hit points
    assert view._hits

    dose, defocus, screen = view._hits[-1]
    view.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, screen, screen, Qt.LeftButton, Qt.LeftButton,
                                     Qt.NoModifier))
    assert win.params.sp_defocus.value() == pytest.approx(defocus)
    assert win.canvas.engine.imager.defocus_nm == pytest.approx(defocus)


def test_a_clicked_point_keeps_one_process_after_the_reanchor_delay(win):
    """A point on Bossung prints on the canvas with the threshold the curve used, even after REANCHOR_DELAY_MS: the
    anchor is at nominal focus, so the delayed re-anchor must leave it where it was."""
    from noviceopc.gui.panels.params import REANCHOR_DELAY_MS
    from noviceopc.preview import cd_along, scan
    from noviceopc.process import resist_threshold

    case = win.case
    result = scan(case.recipe, case.target(), doses=(1.0,), defocuses=(0.0, 40.0),
                  quality=win.canvas.engine.quality)
    point = next(p for p in result.points if p.defocus_nm == 40.0)
    assert point.cd_nm is not None
    view = win.process_window.view
    view.set_scan(result)
    view.grab()                                                    # painting records the hit points
    dose, defocus, screen = next(hit for hit in view._hits if hit[1] == 40.0)
    view.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, screen, screen, Qt.LeftButton, Qt.LeftButton,
                                     Qt.NoModifier))
    _pump(REANCHOR_DELAY_MS / 1000.0 + 0.25)                      # let the delayed re-anchor fire

    nominal = case.recipe.threshold()
    assert win.params.sp_defocus.value() == pytest.approx(40.0)
    assert win.params.threshold() == pytest.approx(nominal, abs=1e-3)   # the spin box shows three decimals
    assert resist_threshold(win.canvas.engine.pm) == pytest.approx(nominal)
    win.reanchor()                                                # a late/manual re-anchor has to keep it too
    assert resist_threshold(win.canvas.engine.pm) == pytest.approx(nominal)
    win.canvas.render_now()
    frame = win.canvas.frame
    canvas_cd = cd_along(frame.aerial, frame.level, frame.grid, result.probe, case.recipe.tone)
    assert canvas_cd == pytest.approx(point.cd_nm, abs=0.2)       # what the plot gave at z = +40 nm


# ------------------------------------------------------------------------------------------------ assist layers
def test_a_second_layer_can_be_an_assist_instead_of_a_target(win, tmp_path, monkeypatch):
    """A SRAF layer joins the mask and leaves the target alone: same fragments, same EPE count, more chrome."""
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)
    eng = win.canvas.engine
    n_frags, n_target = len(eng.fl.frags), len(eng.target)
    n_mask = len(win.canvas.frame.mask)

    _tick(win, (2, 0), 5, True)                                 # the Assist column

    assert win.assists == {(2, 0)} and win.simulated == {(1, 0)}
    assert len(eng.fl.frags) == n_frags                          # no fragments on an assist
    assert len(eng.target) == n_target                           # and it is not a target
    assert len(win.canvas.frame.mask) == n_mask + 2              # but it is in the mask
    assert len(win.canvas.frame.epe) == n_frags                  # EPE is measured on the target only
    assert win.process_window.assists                            # the window scans with the bars in the mask
    assert win.canvas.grab().width() > 0


def test_ticking_a_layer_as_target_clears_its_assist_tick(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)
    _tick(win, (2, 0), 5, True)
    assert win.assists == {(2, 0)}

    _tick(win, (2, 0), 4, True)                                  # back to Target

    assert win.simulated == {(1, 0), (2, 0)} and win.assists == set()
    assert win.layers.assists() == set()                         # the panel cleared the sibling cell
    assert sorted({p.key for p in win.canvas.engine.target}) == [(1, 0), (2, 0)]


def test_an_assist_layer_cannot_be_the_only_layer(win, tmp_path, monkeypatch):
    """Assist-only means nothing to print: the engine cannot be built, so the tick snaps back."""
    path = _write_gds(tmp_path / "one.gds", [(7, 3, 3)])
    _open(win, monkeypatch, path)
    _tick(win, (7, 3), 5, True)

    assert win.simulated == {(7, 3)} and win.assists == set()
    assert win.layers.simulated() == {(7, 3)} and win.layers.assists() == set()
    assert "目标" in win.statusBar().currentMessage()


def test_opening_a_layout_drops_earlier_assist_layers(win, tmp_path, monkeypatch):
    path = _write_gds(tmp_path / "two.gds", [(1, 0, 4), (2, 0, 2)])
    _open(win, monkeypatch, path)
    _tick(win, (2, 0), 5, True)
    assert win.assists

    _open(win, monkeypatch, _write_gds(tmp_path / "other.gds", [(4, 0, 2)]))

    assert win.assists == set() and not win.canvas.engine.assists


def test_assist_bars_can_be_placed_from_the_window(win):
    """The bars are placed on their own layer, ticked as assist, and the corrections already made are untouched."""
    canvas, panel = win.canvas, win.sraf
    win.select_worst()
    win.auto_step()
    win.auto_step()
    before_deltas = np.array(canvas.engine.deltas)
    before_frags = len(canvas.engine.fl.frags)
    before_target = len(canvas.engine.target)
    before_history = len(win.history)

    panel.btn_sraf.click()
    _settle(win)

    assert win.assists, "the button placed nothing"
    key = win.assists.pop()
    win.assists.add(key)
    assert key[0] == 1 and key[1] == 1                      # target layer's datatype + 1
    assert win.polygons[key] and key not in win.simulated
    assert len(win.canvas.engine.assists) == len(win.polygons[key])
    assert len(canvas.engine.target) == before_target and len(canvas.engine.fl.frags) == before_frags
    assert np.allclose(canvas.engine.deltas, before_deltas)  # a mask change that keeps the target changes no shift
    assert len(win.history) == before_history                # ... and does not start a new experiment
    assert len(canvas.frame.mask) == before_target + len(win.polygons[key])
    assert f"{key[0]}:{key[1]}" in win.statusBar().currentMessage()
    assert canvas.grab().width() > 0


def test_placing_assists_twice_replaces_them_instead_of_stacking_layers(win):
    panel = win.sraf
    panel.btn_sraf.click()
    _settle(win)
    first = set(win.assists)
    panel.btn_sraf.click()
    _settle(win)
    assert win.assists == first                              # same layer, same count: re-placed, not duplicated
    assert sorted(win.polygons) == [(1, 0)] + sorted(first)


def test_a_placement_that_would_not_fit_is_rolled_back(win, monkeypatch):
    """The engine refuses a field over the grid budget; the layout and the layer sets must go back with it."""
    from noviceopc.gui import mainwindow as mw

    monkeypatch.setattr(mw, "MAX_GRID_PIXELS", 1)               # nothing fits
    monkeypatch.setattr(mw.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    polygons_before = {k: list(v) for k, v in win.polygons.items()}
    visible_before, simulated_before, assists_before = set(win.visible), set(win.simulated), set(win.assists)

    win.sraf.btn_sraf.click()
    _settle(win)

    assert win.polygons.keys() == polygons_before.keys()        # no half-placed layer was left behind
    assert win.visible == visible_before and win.simulated == simulated_before
    assert win.assists == assists_before == set()               # no layer claims to hold bars
    assert not win.canvas.engine.assists                        # the engine was never touched
    assert "已还原" in win.statusBar().currentMessage()          # and the status says it did not happen
    assert "已放置" not in win.statusBar().currentMessage()
    assert win.layers.assists() == set()                        # the panel shows the rolled-back truth


def test_a_comparison_follows_its_step_when_the_history_drops_the_oldest(win):
    from noviceopc.gui.history import History

    win.history = History(limit=2)
    win.reset_corrections()                                     # step 0
    win.auto_step()                                             # step 1
    win.set_ghost(1)
    assert win._ghost_index == 1
    ghost = win.history.entries[1].deltas

    win.auto_step()                                             # step 2 drops step 0 from the front

    assert win._ghost_index == 0
    assert np.allclose(win.history.entries[0].deltas, ghost)    # still the step that was chosen, not a neighbour
    assert win.canvas.ghost

    win.set_ghost(0)
    win.auto_step()                                             # drops the chosen step itself

    assert win._ghost_index is None and not win.canvas.ghost    # the comparison goes, rather than drifting



# ------------------------------------------------------------------------------------------------ illumination
def test_every_illumination_kind_is_selectable_and_previewed(win):
    from noviceopc.process.source import KINDS

    panel = win.params
    view = panel.source_view
    kinds = [panel.cmb_source.itemData(i) for i in range(panel.cmb_source.count())]
    assert kinds == list(KINDS)
    for kind in kinds:
        panel.cmb_source.setCurrentIndex(panel.cmb_source.findData(kind))
        assert win.canvas.engine.imager.source.kind == kind
        assert view.source is not None and view.source.kind == kind
        image = view.intensity()
        assert image is not None and float(image.max()) > 0.5      # every shape lights something in the pupil
        assert view.grab().width() > 0                             # and paints without a crash
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("conventional"))
    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_source_parameters_drive_the_engine_and_the_preview(win):
    panel = win.params
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("quasar"))
    assert panel.sp_rotate.value() == 45.0
    assert not panel.cmb_orientation.isVisibleTo(panel)            # a quasar has no x/y orientation combo
    assert panel.sp_rotate.isVisibleTo(panel)
    before = panel.source_view.intensity().copy()

    panel.sp_opening.setValue(60.0)
    assert win.canvas.engine.imager.source.opening_deg == 60.0
    assert not np.array_equal(before, panel.source_view.intensity())
    panel.sp_rotate.setValue(0.0)
    assert win.canvas.engine.imager.source.rotate_deg == 0.0

    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("dipole"))
    panel.cmb_orientation.setCurrentIndex(panel.cmb_orientation.findData("y"))
    assert win.canvas.engine.imager.source.orientation == "y"
    assert panel.cmb_orientation.isVisibleTo(panel) and not panel.sp_poles.isVisibleTo(panel)

    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("multipole"))
    span_before = panel.source_view.intensity().copy()
    panel.sp_poles.setValue(6)
    assert win.canvas.engine.imager.source.poles == 6
    assert not np.array_equal(span_before, panel.source_view.intensity())
    assert panel.sp_poles.isVisibleTo(panel) and not panel.sp_sigma.isVisibleTo(panel)

    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("gaussian"))
    assert panel.sp_sigma.isVisibleTo(panel) and not panel.sp_sigma_in.isVisibleTo(panel)
    panel.sp_sigma.setValue(0.15)
    assert win.canvas.engine.imager.source.sigma == pytest.approx(0.15)

    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_annular_has_a_real_ring_after_switching_from_conventional(win):
    """Sync must not turn conventional's sigma into sigma_out too: a zero-width ring would image nothing."""
    panel = win.params
    assert panel.cmb_source.currentData() == "conventional"
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("annular"))
    source = win.canvas.engine.imager.source
    assert source.sigma_in < source.sigma_out
    image = panel.source_view.intensity()
    assert float(image.max()) > 0.5 and float((image > 0).mean()) > 0.1
    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_painting_a_freeform_pixel_source_recomputes_after_the_brush_settles(win):
    from PySide6.QtGui import QMouseEvent

    from noviceopc.process.source import PIXEL_N

    panel, view = win.params, win.params.source_view
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("pixel"))
    assert panel.lbl_pixel_note.isVisibleTo(panel)
    source = win.canvas.engine.imager.source
    assert source.kind == "pixel" and sum(source.pixels) > 0

    view.resize(320, 186)
    rect = view._plot_rect()
    pixels = list(source.pixels)
    lit = pixels.index(1.0)
    j, i = divmod(lit, PIXEL_N)
    cx = -1.0 + (i + 0.5) * 2.0 / PIXEL_N
    cy = -1.0 + (j + 0.5) * 2.0 / PIXEL_N
    pos = view._to_screen(cx, cy, rect)

    def event(kind, button):
        return QMouseEvent(kind, pos, pos, button, button, Qt.NoModifier)

    view.mousePressEvent(event(QMouseEvent.Type.MouseButtonPress, Qt.RightButton))
    assert win.canvas.engine.imager.source.pixels[lit] == 1.0     # press only updates the preview
    assert view.source.pixels[lit] == 0.0
    assert panel._pixel_timer.isActive()
    view.mouseReleaseEvent(event(QMouseEvent.Type.MouseButtonRelease, Qt.RightButton))
    assert win.canvas.engine.imager.source.pixels[lit] == 1.0     # release still only arms the settle timer
    assert panel._pixel_timer.isActive()
    panel.cancel_reanchor()                                     # keep the 600 ms re-anchor out of this test
    assert _wait_for(lambda: win.canvas.engine.imager.source.pixels[lit] == 0.0)
    assert not panel._pixel_timer.isActive()                    # recomputed once the brush was still
    assert float(view.intensity()[int((cy + 1.12) / 2.24 * (view.intensity().shape[0] - 1)),
                                  int((cx + 1.12) / 2.24 * (view.intensity().shape[1] - 1))]) == 0.0
    panel.cancel_reanchor()                                     # do not let the 600 ms re-anchor fire mid-test
    win.canvas._timer.stop()

    view.mousePressEvent(event(QMouseEvent.Type.MouseButtonPress, Qt.LeftButton))
    view.mouseReleaseEvent(event(QMouseEvent.Type.MouseButtonRelease, Qt.LeftButton))
    assert win.canvas.engine.imager.source.pixels[lit] == 0.0
    assert _wait_for(lambda: win.canvas.engine.imager.source.pixels[lit] == 1.0)
    assert view.grab().width() > 0
    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_rapid_pixel_strokes_are_coalesced_into_one_recompute(win):
    from PySide6.QtGui import QMouseEvent

    from noviceopc.process.source import PIXEL_N

    panel, view = win.params, win.params.source_view
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("pixel"))
    calls: list[int] = []
    panel.opticsEdited.connect(lambda: calls.append(1))
    source = win.canvas.engine.imager.source
    pixels = list(source.pixels)
    lit = [k for k, v in enumerate(pixels) if v > 0]
    first, second = lit[0], lit[-1]
    view.resize(320, 186)
    rect = view._plot_rect()

    def click(index, button):
        j, i = divmod(index, PIXEL_N)
        pos = view._to_screen(-1.0 + (i + 0.5) * 2.0 / PIXEL_N, -1.0 + (j + 0.5) * 2.0 / PIXEL_N, rect)
        view.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, pos, pos, button, button, Qt.NoModifier))
        view.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, pos, button, button,
                                           Qt.NoModifier))

    click(first, Qt.RightButton)
    click(second, Qt.RightButton)
    assert not calls                                            # both strokes happen inside one settle window
    assert win.canvas.engine.imager.source.pixels[first] == 1.0
    assert panel._pixel_timer.isActive()
    panel.cancel_reanchor()                                     # keep the delayed re-anchor out of this test
    assert _wait_for(lambda: len(calls) >= 1)
    _pump(0.2)                                                  # a stray second timer would have fired by now
    assert len(calls) == 1                                     # one recompute for the whole burst
    after = win.canvas.engine.imager.source
    assert after.kind == "pixel" and after.pixels[first] == 0.0 and after.pixels[second] == 0.0
    assert not panel._pixel_timer.isActive()
    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_switching_kind_cancels_a_pending_pixel_recompute(win):
    from PySide6.QtGui import QMouseEvent

    from noviceopc.gui.panels.params import PIXEL_SETTLE_MS
    from noviceopc.process.source import PIXEL_N

    panel, view = win.params, win.params.source_view
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("pixel"))
    source = win.canvas.engine.imager.source
    lit = list(source.pixels).index(1.0)
    view.resize(320, 186)
    j, i = divmod(lit, PIXEL_N)
    pos = view._to_screen(-1.0 + (i + 0.5) * 2.0 / PIXEL_N, -1.0 + (j + 0.5) * 2.0 / PIXEL_N, view._plot_rect())
    view.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, pos, pos, Qt.RightButton, Qt.RightButton,
                                     Qt.NoModifier))
    view.mouseReleaseEvent(QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, pos, Qt.RightButton, Qt.RightButton,
                                       Qt.NoModifier))
    assert panel._pixel_timer.isActive()
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("annular"))
    assert not panel._pixel_timer.isActive()
    panel.cancel_reanchor()
    _pump(PIXEL_SETTLE_MS / 1000.0 + 0.15)
    assert win.canvas.engine.imager.source.kind == "annular"    # the stale pixel commit never fired
    win.canvas._timer.stop()


def test_choosing_a_node_syncs_the_source_form_and_preview(win):
    panel = win.params
    panel.cmb_node.setCurrentIndex(panel.cmb_node.findData("node_45"))
    _settle(win)
    assert panel.cmb_source.currentData() == "quasar"
    assert win.canvas.engine.imager.source.kind == "quasar"
    assert panel.sp_rotate.value() == pytest.approx(45.0)
    assert panel.source_view.source is not None and panel.source_view.source.kind == "quasar"
    assert panel.cmb_node.currentData() == "node_45"             # the extended source still matches the preset
    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_pixel_brush_intensity_and_grid_size_are_adjustable(win):
    from PySide6.QtGui import QMouseEvent

    from noviceopc.process.source import PIXEL_N

    panel, view = win.params, win.params.source_view
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("pixel"))
    assert panel.sp_brush.isVisibleTo(panel) and panel.sp_pixel_grid.isVisibleTo(panel)
    assert panel.sp_pixel_grid.value() == PIXEL_N
    panel.sp_brush.setValue(0.5)
    assert view.brush == pytest.approx(0.5)

    view.resize(320, 186)
    source = win.canvas.engine.imager.source
    lit = list(source.pixels).index(1.0)
    n = view.source.pixel_n
    j, i = divmod(lit, n)
    pos = view._to_screen(-1.0 + (i + 0.5) * 2.0 / n, -1.0 + (j + 0.5) * 2.0 / n, view._plot_rect())
    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, pos, pos, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    release = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, pos, pos, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    view.mousePressEvent(press)
    view.mouseReleaseEvent(release)
    assert view.source.pixels[lit] == pytest.approx(0.5)          # the brush writes grayscale, not just 0/1
    assert win.canvas.engine.imager.source.pixels[lit] == 1.0
    panel.cancel_reanchor()
    assert _wait_for(lambda: abs(win.canvas.engine.imager.source.pixels[lit] - 0.5) < 1e-6)
    win.canvas._timer.stop()

    panel.sp_pixel_grid.setValue(5)                               # resample to a coarser grid
    assert view.source.pixel_n == 5 and len(panel._pixels) == 25
    assert panel._pixel_timer.isActive()
    assert win.canvas.engine.imager.source.pixel_n == PIXEL_N      # not until the grid change settles
    assert _wait_for(lambda: win.canvas.engine.imager.source.pixel_n == 5)
    assert view.grab().width() > 0
    panel.cancel_reanchor()
    win.canvas._timer.stop()


def test_source_file_import_and_export_from_the_panel(win, tmp_path, monkeypatch):
    from noviceopc.gui.panels import params as params_mod
    from noviceopc.process.source import EXPORT_GRID, Source, default_pixels
    from noviceopc.process.source_io import read_source_map, write_source_map

    panel = win.params
    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("annular"))
    panel.cancel_reanchor()
    win.canvas._timer.stop()

    src_path = tmp_path / "imported.src"
    imported = Source.pixel(default_pixels(5))
    write_source_map(src_path, imported)
    monkeypatch.setattr(params_mod.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(src_path), "")))
    panel.btn_load_source.click()
    assert panel.cmb_source.currentData() == "pixel"
    assert panel.sp_pixel_grid.value() == 5
    assert win.canvas.engine.imager.source.kind == "pixel"
    assert win.canvas.engine.imager.source.pixel_n == 5
    assert panel.source_view.source is not None and panel.source_view.source.pixel_n == 5
    assert np.allclose(win.canvas.engine.imager.source.pixels, imported.pixels)
    assert "已载入" in win.statusBar().currentMessage()
    panel.cancel_reanchor()
    win.canvas._timer.stop()

    out_pixel = tmp_path / "pixels.src"
    monkeypatch.setattr(params_mod.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out_pixel), "")))
    panel.btn_save_source.click()
    back = read_source_map(out_pixel)
    assert back.pixel_n == 5 and np.allclose(back.pixels, imported.pixels, atol=1e-6)
    assert "已导出" in win.statusBar().currentMessage()

    panel.cmb_source.setCurrentIndex(panel.cmb_source.findData("quasar"))
    panel.cancel_reanchor()
    win.canvas._timer.stop()
    out_q = tmp_path / "quasar.src"
    monkeypatch.setattr(params_mod.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out_q), "")))
    panel.btn_save_source.click()
    sampled = read_source_map(out_q)
    assert sampled.kind == "pixel" and sampled.pixel_n == EXPORT_GRID
    assert max(sampled.pixels) == pytest.approx(1.0)
    assert "已导出" in win.statusBar().currentMessage()


def test_importing_a_bad_source_file_keeps_the_previous_source(win, tmp_path, monkeypatch):
    from noviceopc.gui.panels import params as params_mod

    panel = win.params
    bad = tmp_path / "bad.src"
    bad.write_text("1 2\n", encoding="utf-8")
    warnings: list[tuple] = []
    monkeypatch.setattr(params_mod.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(bad), "")))
    monkeypatch.setattr(params_mod.QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a)))
    before_kind = panel.cmb_source.currentData()
    before_pixels = tuple(panel._pixels)
    panel.btn_load_source.click()
    assert warnings
    assert panel.cmb_source.currentData() == before_kind
    assert tuple(panel._pixels) == before_pixels


# ------------------------------------------------------------------------------------------------ SRAF tab
def test_sraf_lives_on_its_own_tab_and_is_a_multi_rule_table(win):
    from noviceopc.process.sraf import SrafRule

    panel = win.sraf
    assert not hasattr(win.layers, "btn_sraf")                  # it moved out of the Layers tab
    assert win.tabs.indexOf(panel) >= 0
    assert panel.table.columnCount() == 7
    assert len(panel.rules()) == 1
    first = panel.rules()[0]
    assert first.type == "bar" and first.space == 150.0 and first.sraf_width == 40.0

    panel.btn_add.click()
    panel.btn_add.click()                                      # three rules can be edited side by side
    assert len(panel.rules()) == 3
    panel._rows[1].combo.setCurrentIndex(panel._rows[1].combo.findData("corner"))
    panel._rows[2].combo.setCurrentIndex(panel._rows[2].combo.findData("line_end"))
    assert [r.type for r in panel.rules()] == ["bar", "corner", "line_end"]
    assert panel.rules()[1].space == 20.0                      # type defaults apply to untouched cells
    assert panel.rules()[2].sraf_width == 25.0 and panel.rules()[2].extension == 10.0

    panel._rows[1].spins["space"].setValue(30.0)
    panel._rows[2].spins["extension"].setValue(15.0)
    assert panel.rules()[1] == SrafRule("corner", space=30.0, width=0.0, sraf_width=40.0, length=0.0,
                                        extension=0.0)
    assert panel.rules()[2].extension == 15.0

    panel._rows[1].button.click()                              # delete the middle rule
    assert [r.type for r in panel.rules()] == ["bar", "line_end"]

    # No cell may be clipped: every column fits its widest cell widget and its header text ("SRAF width", "150.0").
    for column in range(panel.table.columnCount()):
        for row in range(panel.table.rowCount()):
            widget = panel.table.cellWidget(row, column)
            if widget is not None:
                assert panel.table.columnWidth(column) >= widget.minimumSizeHint().width()
        header = panel.table.horizontalHeaderItem(column)
        assert panel.table.columnWidth(column) >= panel.table.horizontalHeader().fontMetrics().horizontalAdvance(
            header.text())


def test_placing_multiple_rules_together_from_the_sraf_tab(win):
    from noviceopc.process.sraf import SrafRule

    panel = win.sraf
    panel.set_rules([
        SrafRule("bar", space=150.0, width=90.0, sraf_width=40.0, length=0.0, extension=-30.0),
        SrafRule("corner", space=20.0, width=90.0, sraf_width=40.0, length=0.0, extension=0.0),
        SrafRule("line_end", space=40.0, width=90.0, sraf_width=20.0, length=0.0, extension=10.0),
    ])
    panel.btn_sraf.click()
    _settle(win)

    assert win.assists == {(1, 1)}
    polys = win.polygons[(1, 1)]
    long_bars = [p for p in polys if abs((p.bbox[3] - p.bbox[1]) - 940.0) < 1e-6]
    squares = [p for p in polys if abs((p.bbox[2] - p.bbox[0]) - 40.0) < 1e-6
               and abs((p.bbox[3] - p.bbox[1]) - 40.0) < 1e-6]
    ends = [p for p in polys if abs((p.bbox[2] - p.bbox[0]) - 110.0) < 1e-6
            and abs((p.bbox[3] - p.bbox[1]) - 20.0) < 1e-6]
    assert len(long_bars) == 2 and len(squares) == 4 and len(ends) == 2
    assert len(polys) == 8 and all(p.key == (1, 1) for p in polys)
    assert len(win.canvas.engine.assists) == 8
    assert "已放置" in win.statusBar().currentMessage()
    assert win.canvas.grab().width() > 0


def test_placing_without_a_rule_keeps_the_layout(win):
    panel = win.sraf
    panel.set_rules([])
    assert panel.rules() == []
    panel.btn_sraf.click()
    _settle(win)
    assert win.assists == set()
    assert set(win.polygons) == {(1, 0)}
    assert "至少一条" in win.statusBar().currentMessage()


def test_typed_sraf_values_are_committed_before_placement(win):
    from PySide6.QtTest import QTest

    panel = win.sraf
    spin = panel._rows[0].spins["length"]
    spin.lineEdit().selectAll()
    QTest.keyClicks(spin, "300")
    assert spin.value() == 0.0                                 # keyboard tracking is off: value() is still stale
    assert panel.rules()[0].length == 300.0                    # reading the rule commits the typed text first

    panel.btn_sraf.click()
    _settle(win)
    polys = win.polygons[(1, 1)]
    assert polys and all(abs(max(p.bbox[2] - p.bbox[0], p.bbox[3] - p.bbox[1]) - 300.0) < 1e-6 for p in polys)
    assert "已放置" in win.statusBar().currentMessage()
    win.params.cancel_reanchor()
    win.canvas._timer.stop()


def test_placing_with_a_width_that_matches_no_edge_clears_previous_assists(win):
    panel = win.sraf
    assert panel.btn_clear.isVisibleTo(panel)
    assert panel.btn_clear.text()

    panel.btn_sraf.click()                                    # default rule (width = any) places on every edge
    _settle(win)
    assert win.assists == {(1, 1)} and win.polygons[(1, 1)]

    panel._rows[0].spins["width"].setValue(20.0)             # no 90 nm edge has CD <= 20
    panel.btn_sraf.click()
    _settle(win)
    assert win.assists == set()
    assert (1, 1) not in win.polygons
    assert win.canvas.engine is not None and win.canvas.engine.assists == []
    assert (1, 0) in win.polygons                            # the target is untouched
    assert "已清除" in win.statusBar().currentMessage()
    win.params.cancel_reanchor()
    win.canvas._timer.stop()


def test_clear_button_removes_assists_and_keeps_target_shifts(win):
    panel = win.sraf
    panel.btn_sraf.click()
    _settle(win)
    assert win.assists == {(1, 1)}
    eng = win.canvas.engine
    eng.set_delta(0, 4.0)
    deltas = eng.deltas.copy()
    target = list(win.polygons[(1, 0)])
    frags = len(eng.fl.frags)

    panel.btn_clear.click()
    _settle(win)
    assert win.assists == set() and (1, 1) not in win.polygons
    assert win.canvas.engine is eng
    assert np.array_equal(eng.deltas, deltas)                # fragment shifts survive
    assert eng.assists == [] and len(eng.target) == len(target) and len(eng.fl.frags) == frags
    assert win.polygons[(1, 0)] == target
    assert "已清除" in win.statusBar().currentMessage()

    panel.btn_clear.click()                                  # nothing left to clear: says so, changes nothing
    assert "没有" in win.statusBar().currentMessage()
    assert win.assists == set()
    win.params.cancel_reanchor()
    win.canvas._timer.stop()

def test_a_view_loads_only_the_panels_it_asks_for(app):
    from noviceopc.gui.mainwindow import MainWindow

    w = MainWindow("isolated_line", "zh", ("params", "inspector"))
    _settle(w)
    try:
        assert set(w.panels) == {"params", "inspector"}
        assert w.tabs.count() == 1
        assert "inspector" in w.docks and "side" in w.docks
        assert not hasattr(w, "layers") and not hasattr(w, "glossary")
        assert w.canvas.frame is not None
        w.auto_step()                                        # commits to the history, which is not loaded here
        assert w.canvas.frame is not None
        w.show_term("epe")                                   # the glossary is not loaded either: the call is a no-op
        assert w.assists == set()
    finally:
        _settle(w)
        w.close()


def test_a_view_without_side_panels_has_no_tab_dock(app):
    from noviceopc.gui.mainwindow import MainWindow

    w = MainWindow("isolated_line", "zh", ("inspector",))
    _settle(w)
    try:
        assert tuple(w.panels) == ("inspector",)
        assert w.tabs.count() == 0 and "side" not in w.docks
        assert w.canvas.frame is not None
    finally:
        _settle(w)
        w.close()


def test_an_unknown_panel_key_is_refused(app):
    from noviceopc.gui.mainwindow import MainWindow

    with pytest.raises(ValueError):
        MainWindow("isolated_line", "zh", ("nope",))


def test_a_lesson_that_pins_a_node_keeps_it_across_a_case_step(app):
    """`case:` reloads a layout; a lesson that pinned a scanner has to come back on that scanner, as the runner does."""
    from noviceopc.gui.mainwindow import MainWindow
    from noviceopc.process import node_by_key, node_matching

    w = MainWindow("isolated_line", "zh", (), node="node_22")
    _settle(w)
    try:
        assert node_matching(w.canvas.require_engine().imager) is node_by_key("node_22")
        w.do_step("case:isolated_line")
        _settle(w)
        assert node_matching(w.canvas.require_engine().imager) is node_by_key("node_22")
    finally:
        _settle(w)
        w.close()


def test_a_threshold_action_moves_or_sets_the_threshold(win):
    """`threshold:+0.03` moves it and `threshold:0.31` sets it -- the runner's grammar, with no mask correction."""
    start = win.threshold()
    before = len(win.history)
    win.do_step("threshold:+0.03")
    assert win.threshold() == pytest.approx(start + 0.03, abs=1e-6)      # the engine keeps the exact number
    assert win.params.threshold() == pytest.approx(start + 0.03, abs=1e-3)   # the form shows the rounded readout
    win.do_step("threshold:0.31")
    assert win.threshold() == pytest.approx(0.31, abs=1e-6)              # absolute, not +0.31
    assert win.params.threshold() == pytest.approx(0.31, abs=1e-3)
    assert len(win.history) == before                                     # nothing moved, so it is not a history step


def test_an_elided_label_keeps_the_whole_text(app):
    from noviceopc.gui.widgets import ElidedLabel

    sentence = "左键拖动边缘 · 滚轮缩放 · 中键/右键平移 · 方向键微调 1 nm（Shift 5 nm）"
    label = ElidedLabel(sentence)
    label.show()
    try:
        label.resize(120, 22)
        QApplication.processEvents()
        assert label.text() != sentence and label.text().endswith("…")
        assert label.full_text() == sentence and label.toolTip() == sentence
    finally:
        label.close()



def test_every_lesson_asks_for_panels_that_exist():
    from noviceopc.gui.panels import PANELS
    from noviceopc.lessons import LESSONS

    known = {spec.key for spec in PANELS}
    for lesson in LESSONS:
        assert set(lesson.all_panels) <= known, lesson.key
