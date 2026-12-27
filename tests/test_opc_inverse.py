"""Inverse (pixel) OPC / ILT: adjoint gradient vs central differences, and the ILT driver end to end.

The vendored `kernel/opc/inverse.py` docstring points at this file for the finite-difference check of its gradient. The
forward model and gradient are exercised directly on a deliberately small grid (32 nm pixels, 90 x 160 nm target), for
both tones and with the binarisation / TV regularisers switched on. The end-to-end test runs the process-layer ILT
driver with its default preset on a 90 x 300 nm rectangle: smooth convergence, clean main mask, non-printing assists,
EPE improvement, printed contour and the mask written to and read back from a GDS file.
"""
from __future__ import annotations

import numpy as np
import pytest

from noviceopc.kernel.geometry import bbox_of, rectangle
from noviceopc.kernel.opc.common import InverseOptions, ProcessModel
from noviceopc.kernel.opc.inverse import InverseProblem
from noviceopc.kernel.optics import Grid
from noviceopc.kernel.resist import ConstantThreshold
from noviceopc.process import case_by_key, correct_opc, default_opc_options
from noviceopc.process.layout_io import read_polygons, write_polygons

FD_STEP = 1e-5


def _small_problem(tone: str = "clear_field", extra: tuple = (), pixel: float = 32.0):
    case = case_by_key("isolated_line")
    base = case.recipe.process_model()
    pm = ProcessModel(base.imager, ConstantThreshold(0.5), tone, base.pixel, base.margin)
    target = [rectangle(-45.0, -80.0, 45.0, 80.0)]
    grid = Grid.from_bbox(bbox_of(target), pixel, 240.0)
    return InverseProblem(target, pm, InverseOptions(pixel=pixel), grid, list(extra))


def _fd(prob: InverseProblem, theta: np.ndarray, iy: int, ix: int, gamma: float, tv: float) -> float:
    plus = theta.copy()
    minus = theta.copy()
    plus[iy, ix] += FD_STEP
    minus[iy, ix] -= FD_STEP
    return (prob.cost_grad(plus, gamma, tv)[0] - prob.cost_grad(minus, gamma, tv)[0]) / (2.0 * FD_STEP)


def test_inverse_gradient_matches_central_differences_for_both_tones_and_regularisers():
    rng = np.random.default_rng(7)
    for tone in ("clear_field", "dark_field"):
        prob = _small_problem(tone=tone)
        theta = rng.uniform(-0.7, 0.7, size=prob.grid.shape)
        ny, nx = prob.grid.shape
        picks = [(1, 1), (ny // 2, nx // 2), (ny - 2, nx - 3), (ny // 3, nx - 2)]
        for gamma, tv in ((0.0, 0.0), (0.05, 0.0), (0.0, 0.4), (0.05, 0.4)):
            J, grad, intensity, coverage = prob.cost_grad(theta, gamma, tv)
            assert np.isfinite(J) and intensity.shape == prob.grid.shape
            assert float(coverage.min()) >= 0.0 and float(coverage.max()) <= 1.0
            assert grad.shape == theta.shape and np.all(np.isfinite(grad))
            for iy, ix in picks:
                fd = _fd(prob, theta, iy, ix, gamma, tv)
                assert fd == pytest.approx(float(grad[iy, ix]), rel=1e-4, abs=1e-6), (tone, gamma, tv, iy, ix)


def test_inverse_gradient_is_zero_where_a_fixed_assist_mask_is_on():
    prob = _small_problem()
    side = prob.grid.pixel
    x0 = prob.grid.x0 + side
    y0 = prob.grid.y0 + side
    assist = rectangle(x0, y0, x0 + 2.0 * side, y0 + 2.0 * side)
    prob = _small_problem(extra=(assist,))
    fixed = prob.e >= 1.0 - 1e-9
    assert int(fixed.sum()) >= 4

    rng = np.random.default_rng(11)
    theta = rng.uniform(-0.7, 0.7, size=prob.grid.shape)
    _, imaging_only, _, _ = prob.cost_grad(theta, 0.0, 0.0)
    assert np.all(imaging_only[fixed] == 0.0)          # the mask term ignores theta under a fixed assist

    iy, ix = (int(v) for v in np.argwhere(fixed)[0])
    assert abs(_fd(prob, theta, iy, ix, 0.0, 0.0)) < 1e-6

    # With regularisers on, they act on the raw coverage m everywhere (including under the fixed assist), but the
    # total cost is still differentiable: central differences must agree with the adjoint at both kinds of pixel.
    _, grad, _, _ = prob.cost_grad(theta, 0.02, 0.2)
    assert _fd(prob, theta, iy, ix, 0.02, 0.2) == pytest.approx(float(grad[iy, ix]), rel=1e-4, abs=1e-6)

    free = np.argwhere((~fixed) & (np.abs(grad) > 1e-4))
    assert len(free) > 0
    iy, ix = (int(v) for v in free[len(free) // 2])
    assert _fd(prob, theta, iy, ix, 0.02, 0.2) == pytest.approx(float(grad[iy, ix]), rel=1e-4, abs=1e-6)


def test_ilt_driver_improves_a_small_pattern_end_to_end(tmp_path):
    case = case_by_key("isolated_line")
    target = [rectangle(-45.0, -150.0, 45.0, 150.0)]
    model = case.recipe.model_for(target)
    options = default_opc_options()
    options.stages = ("inverse",)
    assert options.inverse.pixel == 12.0 and options.inverse.iterations == 20
    assert options.inverse.step == pytest.approx(0.25) and options.inverse.min_feature == 12.0
    assert options.inverse.tol == pytest.approx(2.0)
    calls: list[tuple[str, int, float, float]] = []
    options.progress = lambda stage, it, rms, worst: calls.append((stage, it, rms, worst))

    result = correct_opc(target, model, options)

    assert result.stage_used == "inverse"
    assert len(result.polygons) == 1
    main = result.polygons[0]
    width, height = main.bbox[2] - main.bbox[0], main.bbox[3] - main.bbox[1]
    assert abs(width - 90.0) < 25.0 and abs(height - 300.0) < 25.0       # clean OPC bias, not a welded blob
    assert abs(0.5 * (main.bbox[0] + main.bbox[2])) < 5.0
    assert abs(0.5 * (main.bbox[1] + main.bbox[3])) < 5.0
    assert 0 < len(result.srafs) <= 8
    target_geom = target[0].to_shapely()
    assert all(not p.to_shapely().intersects(target_geom) for p in result.srafs)
    assert all(p.area >= 200.0 for p in result.srafs)

    assert result.epe_before["n"] > 0 and result.epe_after["n"] == result.epe_before["n"]
    assert result.epe_after["rms"] < 0.4 * result.epe_before["rms"]
    assert result.epe_after["max"] < 0.5 * result.epe_before["max"]
    assert result.mrc["ok"] is True

    assert len(result.log) == 21
    assert [record["iter"] for record in result.log] == list(range(21))
    assert all(record["stage"] == "inverse" for record in result.log)
    assert result.log[-1]["rms"] < 0.35 * result.log[0]["rms"]
    assert result.log[-1]["stop"] == "tol" and result.epe_after["rms"] < options.inverse.tol
    assert [call[:2] for call in calls] == [("inverse", i) for i in range(21)]

    mask = result.polygons + result.srafs
    grid = model.grid_for(target + mask)
    printed = model.simulate(mask, grid).contours
    assert len(printed) == 1                                            # the assists do not print as extra features

    out = tmp_path / "ilt_mask.gds"
    write_polygons(out, mask)
    back = read_polygons(out)
    assert len(back) == len(mask)
    # GDS stores integer database units (1 nm here), so the areas match to the rounding of the outline.
    assert sum(p.area for p in back) == pytest.approx(sum(p.area for p in mask), rel=1e-2)
    assert sorted(p.key for p in back) == sorted(p.key for p in mask)


def test_ilt_stops_at_its_convergence_tolerance_after_the_warmup():
    case = case_by_key("isolated_line")
    target = [rectangle(-45.0, -150.0, 45.0, 150.0)]
    model = case.recipe.model_for(target)
    options = default_opc_options()
    options.stages = ("inverse",)
    options.inverse.iterations = 8
    options.inverse.tol = 50.0                                          # any real EPE is below this
    calls: list[int] = []
    options.progress = lambda stage, it, rms, worst: calls.append(it)

    result = correct_opc(target, model, options)

    # min(iterations, max(4, iterations // 4)) = 4: the huge tolerance cannot stop before the warm-up.
    assert [record["iter"] for record in result.log] == [0, 1, 2, 3, 4]
    assert [record["iter"] for record in result.log] == calls
    assert result.log[-1]["stop"] == "tol"
    assert result.epe_after["rms"] < options.inverse.tol and result.polygons


def test_model_stage_stops_when_max_epe_is_below_tol():
    case = case_by_key("isolated_line")
    target = [rectangle(-45.0, -150.0, 45.0, 150.0)]
    model = case.recipe.model_for(target)
    options = default_opc_options()
    options.stages = ("model",)
    options.model.max_iter = 10
    options.model.tol = 50.0                                            # the starting mask already passes

    result = correct_opc(target, model, options)

    assert result.stage_used == "model"
    assert len(result.log) == 1 and result.log[-1]["iter"] == 0
    assert result.log[-1]["max"] < 50.0 and result.log[-1]["stop"] == "tol"


def test_ilt_reports_max_iter_when_the_returned_mask_stays_above_tol():
    case = case_by_key("isolated_line")
    target = [rectangle(-45.0, -150.0, 45.0, 150.0)]
    model = case.recipe.model_for(target)
    options = default_opc_options()
    options.stages = ("inverse",)
    options.inverse.pixel = 16.0
    options.inverse.iterations = 4
    options.inverse.tol = 0.1                                           # unreachable in four rounds

    result = correct_opc(target, model, options)

    assert [record["iter"] for record in result.log] == [0, 1, 2, 3, 4]
    assert result.log[-1]["stop"] == "max_iter"
    assert result.epe_after["rms"] >= options.inverse.tol
