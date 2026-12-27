"""Automatic OPC in the GUI: the dialog worker, progress and stop, and applying the result as a history step."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.opc.common import OPCOptions, OPCResult
from noviceopc.kernel.opc.engine import correct
from noviceopc.preview import engine_for, recover_deltas
from noviceopc.process import case_by_key, default_opc_options
from noviceopc.process.opc_config import read_opc_config, write_opc_config


def _wait(condition, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


def _settle(win, timeout: float = 120.0) -> None:
    _wait(lambda: not win.busy and not win.warming, timeout)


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
    _settle(w)
    w.close()


# ------------------------------------------------------------------------------------------------ delta recovery
def test_recover_deltas_round_trips_a_fragment_shifted_mask():
    case = case_by_key("isolated_line")
    eng = engine_for(case.target(), case.recipe)
    deltas = np.linspace(-12.0, 12.0, len(eng.fl.frags))
    mask = eng.fl.build(deltas.tolist())

    back = recover_deltas(eng.fl, mask)
    assert back is not None
    assert np.allclose(back, deltas, atol=1e-6)


def test_recover_deltas_refuses_geometry_that_is_not_fragment_shifts():
    case = case_by_key("isolated_line")
    eng = engine_for(case.target(), case.recipe)
    mask = eng.fl.build([0.0] * len(eng.fl.frags))
    assert recover_deltas(eng.fl, list(mask) + [rectangle(-120.0, -120.0, -90.0, -90.0)]) is None
    assert recover_deltas(eng.fl, []) is None


# ------------------------------------------------------------------------------------------------ dialog
def test_dialog_runs_model_opc_on_the_worker_and_reports_progress(win):
    from noviceopc.gui.opc_dialog import AutoOpcDialog

    dialog = AutoOpcDialog(win, win._target(), win._opc_model(), None)
    assert dialog.cmb_stage.currentData() == "model"
    assert dialog.sp_max_iter.value() == 20 and dialog.sp_tol.value() == pytest.approx(1.0)
    assert "默认" in dialog.lbl_config.text() and dialog.lbl_status.text() == "就绪"
    assert not dialog.lbl_assist_note.isVisibleTo(dialog)
    ticks: list[tuple] = []
    dialog.tick.connect(lambda *args: ticks.append(args))

    dialog.sp_max_iter.setValue(1)
    dialog.start()
    assert dialog._running
    _wait(lambda: not dialog._running)

    assert dialog.opc_result is not None and dialog.opc_result.stage_used == "model"
    assert dialog.opc_options is not None and dialog.opc_options.model.max_iter == 1
    assert dialog.opc_options.progress is None                # the stored options do not keep the worker callback
    assert dialog.result() == 1                               # accepted
    assert ticks and ticks[-1][0] == "model"                 # stage, iteration, rms, max
    assert "model" in dialog.lbl_status.text()
    assert dialog.grab().width() > 0


def test_dialog_stop_cancels_the_run(win):
    from noviceopc.gui.opc_dialog import AutoOpcDialog

    options = OPCOptions()
    options.model.max_iter = 80
    dialog = AutoOpcDialog(win, win._target(), win._opc_model(), options)
    dialog.start()
    dialog.btn_stop.click()                                    # the Stop button
    assert "停止" in dialog.lbl_status.text()
    _wait(lambda: not dialog._running)
    assert dialog.opc_result is None and dialog.opc_options is None
    assert "取消" in dialog.lbl_status.text()
    assert not dialog.progress.isVisible()
    assert dialog.btn_run.isEnabled()


def test_dialog_loads_and_saves_an_opc_json_keeping_unshown_fields(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from noviceopc.gui.opc_dialog import AutoOpcDialog

    base = OPCOptions()
    base.stages = ("sraf", "inverse")
    base.model.max_iter = 7
    base.model.tol = 0.3
    base.inverse.iterations = 12
    base.mrc.min_width = 25.0
    base.mrc.min_space = 35.0
    base.mrc.max_bias = 45.0
    base.mrc.grid = 2.0
    base.fragments.max_len = 111.0
    base.rule.serif = 9.0
    base.sraf.pitch = 130.0
    path = tmp_path / "opc.json"
    write_opc_config(path, base)

    dialog = AutoOpcDialog(win, win._target(), win._opc_model(), None)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(path), "")))
    dialog.btn_load.click()
    assert dialog.config_path == str(path) and str(path) in dialog.lbl_config.text()
    assert dialog.cmb_stage.currentData() == "inverse" and dialog.chk_sraf.isChecked()
    assert dialog.sp_max_iter.value() == 7 and dialog.sp_tol.value() == pytest.approx(0.3)
    assert dialog.sp_inverse_iter.value() == 12
    assert dialog.sp_min_width.value() == pytest.approx(25.0) and dialog.sp_grid.value() == pytest.approx(2.0)
    assert dialog.sp_max_iter.isEnabled() is False and dialog.sp_inverse_iter.isEnabled() is True

    dialog.sp_max_iter.setValue(9)
    dialog.sp_grid.setValue(1.5)
    out = tmp_path / "saved.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    dialog.btn_save.click()
    saved = read_opc_config(out)
    assert saved.stages == ("sraf", "inverse")                # the chosen stage and sraf flag are saved
    assert saved.model.max_iter == 9 and saved.mrc.grid == pytest.approx(1.5)
    assert saved.fragments.max_len == 111.0 and saved.rule.serif == 9.0 and saved.sraf.pitch == 130.0
    assert saved.inverse.iterations == 12 and saved.mrc.min_width == 25.0


# ------------------------------------------------------------------------------------------------ applying results
def test_apply_auto_opc_writes_deltas_a_history_step_undo_and_ghost(win):
    eng = win.canvas.engine
    assert len(win.history) == 1
    rms0 = win.history.current.epe_rms
    options = OPCOptions(stages=("model",))
    options.model.max_iter = 1
    result = correct(win._target(), win._opc_model(), options)

    assert win._apply_auto_opc(result, options) is True
    assert eng.fixed_mask is None                             # a fragment-shift result stays draggable
    assert np.abs(eng.deltas).sum() > 0.0
    recovered = recover_deltas(eng.fl, result.polygons)
    assert recovered is not None and np.allclose(eng.deltas, recovered)

    assert len(win.history) == 2 and win.history.index == 1
    snapshot = win.history.current
    assert snapshot.label.render() == "自动 OPC（model）"
    assert snapshot.epe_rms < rms0 and snapshot.mask is None and snapshot.assists == ()
    assert "已应用" in win.statusBar().currentMessage()

    win.set_ghost(0)
    assert win.canvas.ghost and len(win.canvas.ghost) == len(eng.fl.build([0.0] * len(eng.fl.frags)))
    win.set_ghost(None)

    win.undo()
    assert np.allclose(eng.deltas, 0.0) and win.history.index == 0
    win.redo()
    assert np.allclose(eng.deltas, recovered) and win.history.index == 1


def test_apply_auto_opc_puts_serifs_into_a_fixed_mask_and_locks_dragging(win):
    eng = win.canvas.engine
    options = OPCOptions(stages=("rule",))
    options.rule.bias_table = [(100.0, 5.0), (1000.0, 0.0)]
    options.rule.serif = 20.0
    result = correct(win._target(), win._opc_model(), options)

    assert win._apply_auto_opc(result, options) is True
    assert eng.fixed_mask is not None and len(eng.fixed_mask) == len(result.polygons)
    assert win.history.current.mask is not None and win.history.current.label.render() == "自动 OPC（rule）"
    assert win.canvas._pick(QPointF(win.canvas.width() / 2, win.canvas.height() / 2)) is None
    assert win.canvas.grab().width() > 0

    count = len(win.history)
    win.auto_step()                                           # the one-step feedback cannot move a fixed mask
    assert len(win.history) == count and "固定" in win.statusBar().currentMessage()

    win.set_ghost(0)                                          # comparing with the initial delta step still works
    assert win.canvas.ghost
    win.set_ghost(None)

    win.reset_corrections()                                   # reset clears the fixed mask back to the drawn target
    assert eng.fixed_mask is None and np.allclose(eng.deltas, 0.0)
    assert win.history.current.mask is None
    win.undo()                                                # and undo brings the fixed mask back
    assert eng.fixed_mask is not None and len(eng.fixed_mask) == len(result.polygons)


def test_apply_auto_opc_with_sraf_writes_an_assist_layer_and_undo_restores_it(win):
    eng = win.canvas.engine
    options = OPCOptions(stages=("sraf", "rule"))
    options.sraf.width = 36.0
    options.sraf.distance = 120.0
    options.sraf.max_bars = 1
    options.sraf.check_print = False
    result = correct(win._target(), win._opc_model(), options)
    assert result.srafs

    assert win._apply_auto_opc(result, options) is True
    assert win.assists == {(1, 1)}
    assert len(win.polygons[(1, 1)]) == len(result.srafs)
    assert (1, 1) in win.visible and (1, 1) not in win.simulated
    assert len(eng.assists) == len(result.srafs)
    snapshot = win.history.current
    assert snapshot.assists is not None
    assert [key for key, _polys, _vis in snapshot.assists] == [(1, 1)]
    assert all(p.key == (1, 1) for p in win.polygons[(1, 1)])

    win.undo()
    assert win.assists == set() and (1, 1) not in win.polygons and not eng.assists
    win.redo()
    assert win.assists == {(1, 1)} and len(win.polygons[(1, 1)]) == len(result.srafs)
    assert len(eng.assists) == len(result.srafs)


def test_window_auto_opc_action_wires_the_dialog_result(win, monkeypatch):
    from noviceopc.gui import mainwindow as mw

    options = OPCOptions(stages=("model",))
    options.model.max_iter = 1
    result = correct(win._target(), win._opc_model(), options)
    seen: dict[str, object] = {}

    class _Dialog:
        def __init__(self, parent, target, model, initial, *, config_path=None, has_assists=False):
            seen.update(initial=initial, config_path=config_path, has_assists=has_assists)
            self.opc_result = result
            self.opc_options = options
            self.config_path = "opc.json"

        def exec(self) -> int:
            return 1

    monkeypatch.setattr(mw, "AutoOpcDialog", _Dialog)
    win.auto_opc()
    assert seen["initial"] is None and seen["has_assists"] is False
    assert win._opc_options is options and win._opc_config_path == "opc.json"
    assert win.history.current.label.render() == "自动 OPC（model）"

    monkeypatch.setattr(mw, "AutoOpcDialog", lambda *a, **k: _Dialog(*a, **k))
    win.auto_opc()                                            # a second open sees the last settings and config path
    assert seen["config_path"] == "opc.json" and win.history.current.label.render() == "自动 OPC（model）"


def test_dialog_exposes_ilt_defaults_and_runs_inverse_through_the_driver(win, monkeypatch):
    from noviceopc.gui import opc_dialog as od

    dialog = od.AutoOpcDialog(win, win._target(), win._opc_model(), None)
    assert dialog.cmb_stage.currentData() == "model"
    assert not dialog.lbl_inverse_note.isVisibleTo(dialog)
    dialog.cmb_stage.setCurrentIndex(dialog.cmb_stage.findData("inverse"))
    assert dialog.lbl_inverse_note.isVisibleTo(dialog)
    assert dialog.sp_inverse_iter.value() == 20
    assert dialog.sp_inverse_tol.value() == pytest.approx(1.5)
    assert dialog.sp_inverse_pixel.value() == pytest.approx(12.0)
    assert dialog.sp_inverse_step.value() == pytest.approx(0.25)
    assert dialog.sp_inverse_min_feature.value() == pytest.approx(12.0)
    assert dialog.sp_inverse_pixel.isEnabled() and not dialog.sp_max_iter.isEnabled()

    dialog.sp_inverse_iter.setValue(3)
    dialog.sp_inverse_tol.setValue(2.5)
    dialog.sp_inverse_pixel.setValue(16.0)
    dialog.sp_inverse_step.setValue(0.2)
    dialog.sp_inverse_min_feature.setValue(8.0)
    seen: dict[str, object] = {}

    def fake_correct(target, model, options):
        seen.update(target=list(target), options=options)
        return OPCResult(polygons=[], srafs=[], log=[], epe_before={}, epe_after={}, stage_used="inverse")

    monkeypatch.setattr(od, "correct_opc", fake_correct)
    dialog.start()
    _wait(lambda: not dialog._running)

    assert dialog.opc_result is not None and dialog.result() == 1
    options = seen["options"]
    assert isinstance(options, OPCOptions) and options.stages == ("inverse",)
    assert options.inverse.iterations == 3 and options.inverse.pixel == pytest.approx(16.0)
    assert options.inverse.tol == pytest.approx(2.5)
    assert options.inverse.step == pytest.approx(0.2) and options.inverse.min_feature == pytest.approx(8.0)
    assert dialog.opc_options is not None and dialog.opc_options.inverse.pixel == pytest.approx(16.0)


def test_apply_inverse_result_places_its_assists_without_the_sraf_flag(win):
    options = default_opc_options()
    options.stages = ("inverse",)
    main = rectangle(-45.0, -150.0, 45.0, 150.0, layer=1, datatype=0)
    assist = rectangle(-120.0, -110.0, -80.0, -70.0, layer=1, datatype=0)
    result = OPCResult(polygons=[main], srafs=[assist], log=[], epe_before={}, epe_after={}, stage_used="inverse")

    assert win._apply_auto_opc(result, options) is True
    assert win.assists == {(1, 1)} and len(win.polygons[(1, 1)]) == 1
    assert len(win.canvas.engine.assists) == 1 and win.canvas.engine.fixed_mask is not None
    assert win.history.current.assists is not None

    win.undo()
    assert win.assists == set() and (1, 1) not in win.polygons and not win.canvas.engine.assists
    win.redo()
    assert win.assists == {(1, 1)} and len(win.canvas.engine.assists) == 1

    empty = OPCResult(polygons=[main], srafs=[], log=[], epe_before={}, epe_after={}, stage_used="inverse")
    assert win._apply_auto_opc(empty, options) is True
    assert win.assists == set() and (1, 1) not in win.polygons and not win.canvas.engine.assists
    win.params.cancel_reanchor()
    win.canvas._timer.stop()
