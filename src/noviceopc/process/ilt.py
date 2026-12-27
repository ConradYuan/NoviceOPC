"""Pixel-based inverse OPC (ILT): the process-layer driver around the vendored inverse forward model.

The vendored `kernel/opc/inverse.py` is a minimal pixel optimisation: a fixed 0.5 binarisation threshold, a fixed
binarisation schedule, no best-iterate selection, and a post-pass that opens/closes the union of every contour (which
can weld nearby SRAFs onto the main feature). This module keeps the exact vendored forward model and adjoint gradient
via :class:`InverseProblem` and adds the pieces an ILT run needs to be usable:

* an ILT preset (``ILT_DEFAULTS``): 12 nm mask pixels, 20 iterations, gentle initial step with exponential decay,
  12 nm minimum feature filter and light polygon simplification;
* best-iterate selection on the simulated contour EPE of the continuous mask;
* binarisation threshold selection on the *actual printed* EPE (0.38 .. 0.50), so the mask handed back is the one
  that prints best, not merely the one closest to grey;
* early stopping on the printed-mask EPE rms of the returned mask (``tol``): a probe at one candidate threshold is
  checked every few iterations after the warm-up and the run stops only when the final cleaned mask measures below
  the threshold;
* component-wise clean-up: every contour is opened on its own, main features are unioned separately from assists,
  tiny pieces are dropped, and any assist that would print is removed;
* an optional fixed-assist stage ('sraf') handled before and re-checked after the inverse run.

The vendored kernel is not modified. ``correct_opc`` is the single entry point used by the CLI and the GUI: it routes
``inverse`` here and delegates every other stage to :func:`kernel.opc.engine.correct` unchanged.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from typing import Any

import numpy as np
from scipy import ndimage
from shapely.geometry import Point
from shapely.geometry import box as _box
from shapely.ops import unary_union

from ..kernel.geometry import Polygon, bbox_of
from ..kernel.layout import Library
from ..kernel.opc.common import (
    InverseOptions,
    OPCOptions,
    OPCResult,
    ProcessModel,
    epe_stats,
    measure_epe,
    mrc_check,
    value_at,
)
from ..kernel.opc.fragments import fragment_polygons
from ..kernel.opc.inverse import InverseProblem
from ..kernel.optics import Grid
from ..kernel.resist import extract_contours

MAIN_STAGES = ("rule", "model", "inverse")
THRESHOLD_CANDIDATES = (0.38, 0.41, 0.44, 0.47, 0.50)
PROBE_THRESHOLD = 0.44      # one of the candidates, used for cheap convergence probes
CHECK_EVERY = 4             # iterations between early-stop probes after the warm-up


@dataclass
class IltOptions(InverseOptions):
    """Vendored inverse options plus the ILT driver's convergence tolerance.

    ``tol`` is in nm and applies to the **printed-mask EPE rms** of the returned result (``epe_after["rms"]``). The
    driver probes a binarised candidate every ``CHECK_EVERY`` iterations after the warm-up
    ``min(iterations, max(4, iterations // 4))`` and stops only when the fully selected, cleaned mask is strictly
    below ``tol``; otherwise it runs to ``iterations``. ``tol = 0`` disables early stopping."""

    tol: float = 2.0


ILT_DEFAULTS = IltOptions(
    pixel=12.0,
    iterations=20,
    step=0.25,
    steepness=40.0,
    gamma_binary=0.02,
    tv=0.0,
    min_feature=12.0,
    manhattan=False,
    simplify=2.0,
    init="target",
    tol=2.0,
)

Shapely = Any          # shapely Polygon / MultiPolygon; the stubs are not installed


def to_ilt_options(inverse: InverseOptions) -> IltOptions:
    """Promote a plain vendored :class:`InverseOptions` to :class:`IltOptions` (keeping its values, adding ``tol``)."""
    if isinstance(inverse, IltOptions):
        return replace(inverse)
    values = {f.name: getattr(inverse, f.name) for f in fields(InverseOptions)}
    return IltOptions(**values, tol=ILT_DEFAULTS.tol)


def default_opc_options() -> OPCOptions:
    """The default :class:`OPCOptions` used by the CLI, the GUI and ``opc --print-defaults``."""
    return OPCOptions(inverse=replace(ILT_DEFAULTS))


def correct_opc(target: Sequence[Polygon], model: ProcessModel,
                options: OPCOptions | None = None) -> OPCResult:
    """Run OPC like :func:`kernel.opc.engine.correct`, with the ``inverse`` stage going through the ILT driver."""
    opts = options or default_opc_options()
    polys = list(target)
    if not polys:
        raise ValueError("target is empty")
    main = [s for s in opts.stages if s in MAIN_STAGES] or ["model"]
    bad = [s for s in opts.stages if s not in MAIN_STAGES + ("sraf",)]
    if bad or len(main) != 1:
        raise ValueError(f"stages must be optional 'sraf' plus exactly one of {MAIN_STAGES}; got {opts.stages}")
    if main[0] != "inverse":
        from ..kernel.opc.engine import correct
        result = correct(polys, model, opts)
        _annotate_model_stop(result, opts)
        return result
    return ilt_opc(polys, model, opts)


def _annotate_model_stop(result: OPCResult, opts: OPCOptions) -> None:
    """Record why the model loop stopped on its last log entry.

    ``tol`` is only reported when the mask actually returned is below the tolerance (max |EPE| < model.tol), so the
    label and the reported EPE agree. The other reasons are kernel stall (4 rounds without a better rms), max_iter,
    or ``other`` when the kernel stopped on a tolerance iterate that was not the returned best mask.
    """
    if result.stage_used != "model" or not result.log:
        return
    last = result.log[-1]
    it = int(last.get("iter", 0))
    after_max = float(result.epe_after.get("max", float("inf")))
    reason: str | None
    if after_max < float(opts.model.tol):
        reason = "tol"
    else:
        best_idx = 0
        best_rms = float("inf")
        for i, record in enumerate(result.log):
            rms = float(record.get("rms", float("inf")))
            if rms < best_rms:
                best_rms, best_idx = rms, i
        if it - best_idx >= 4:                  # matches STALL in kernel.opc.model
            reason = "stall"
        elif it == int(opts.model.max_iter):
            reason = "max_iter"
        else:
            reason = "other"
    last["stop"] = reason


# ------------------------------------------------------------------------------------------------ shapely helpers
def _parts(geom: Shapely) -> list[Shapely]:
    """Flatten a shapely geometry into its polygon parts (holes stay inside their polygon)."""
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    if hasattr(geom, "geoms"):
        out: list[Shapely] = []
        for sub in geom.geoms:
            out.extend(_parts(sub))
        return out
    return []


def _open(geom: Shapely, half: float) -> Shapely:
    """Morphological opening: drops features narrower than ``2 * half`` without joining separate shapes."""
    if half <= 0.0:
        return geom
    return geom.buffer(-half, join_style=2).buffer(half, join_style=2)


def _raw_contours(m: np.ndarray, grid: Grid, io: InverseOptions, threshold: float, layer: int,
                  dtype: int) -> list[Shapely]:
    if io.manhattan:
        bright = m >= threshold
        boxes: list[Shapely] = []
        pix = grid.pixel
        for iy in range(grid.ny):
            row = bright[iy]
            if not row.any():
                continue
            d = np.diff(np.concatenate([[0], row.astype(int), [0]]))
            for s, e in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1), strict=True):
                boxes.append(_box(grid.x0 + s * pix, grid.y0 + iy * pix,
                                  grid.x0 + e * pix, grid.y0 + (iy + 1) * pix))
        return [unary_union(boxes)] if boxes else []
    return [p.to_shapely() for p in extract_contours(m, grid, threshold, "bright", layer, dtype)]


def _binarize(m: np.ndarray, grid: Grid, target_union: Shapely, io: InverseOptions, threshold: float,
              layer: int, dtype: int) -> tuple[list[Polygon], list[Shapely]]:
    """Threshold ``m`` into main features and assists, cleaning each component on its own.

    Main contours are opened, unioned and simplified; assists are opened separately, filtered by area and clearance,
    and never merged into the main mask. Returns kernel polygons for the main features and shapely assists; the caller
    checks assists for printability with the simulated field.
    """
    main_raw: list[Shapely] = []
    assist_raw: list[Shapely] = []
    for geom in _raw_contours(m, grid, io, threshold, layer, dtype):
        for part in _parts(geom):
            if part.intersects(target_union):
                main_raw.append(part)
            else:
                assist_raw.append(part)

    half = max(0.0, float(io.min_feature)) / 2.0
    opened = _parts(unary_union([_open(g, half) for g in main_raw])) if main_raw else []
    opened = [g for g in opened if g.area > 1e-9]
    if not opened and main_raw:                           # min_feature larger than the whole feature: keep the raw main
        opened = [g for g in main_raw if g.area > 1e-9]
    main_union = unary_union(opened) if opened else None

    main_polys: list[Polygon] = []
    if main_union is not None:
        for part in _parts(main_union):
            if io.simplify > 0:
                part = part.simplify(io.simplify, preserve_topology=True)
            main_polys.extend(Polygon.from_shapely(part, layer, dtype))

    assists: list[Shapely] = []
    min_area = max(200.0, float(io.min_feature) ** 2)
    clearance = max(2.0, 0.25 * float(io.min_feature))
    for geom in assist_raw:
        for part in _parts(_open(geom, half)):
            if part.area < min_area:
                continue
            if main_union is not None and part.distance(main_union) < clearance:
                continue
            if io.simplify > 0:
                part = part.simplify(io.simplify, preserve_topology=True)
            assists.append(part)
    return main_polys, assists


# ------------------------------------------------------------------------------------------------ EPE / printing
def _evaluate(mask: Sequence[Polygon], target: Sequence[Polygon], pm: ProcessModel, opts: OPCOptions,
              points: np.ndarray, normals: np.ndarray):
    """EPE of ``mask`` against ``target`` plus the field needed to test assists for printability."""
    grid = pm.grid_for(list(target) + list(mask))
    aerial = pm.imager.image(list(mask), grid, tone=pm.tone, supersample=pm.supersample)
    field, level = pm.resist.field(aerial, grid.pixel)
    epe = measure_epe(field, level, grid, points, normals, pm.inside_feature, opts.model.search)
    return epe_stats(epe), field, level, grid


def _prints(geom: Shapely, field: np.ndarray, level: float, grid: Grid, pm: ProcessModel) -> bool:
    """Whether an assist polygon has any interior point inside the printed resist feature."""
    x0, y0, x1, y1 = geom.bounds
    if x1 - x0 <= 1e-9 or y1 - y0 <= 1e-9:
        return True
    xs = np.linspace(x0, x1, 7)[1:-1]
    ys = np.linspace(y0, y1, 7)[1:-1]
    found = [(x, y) for y in ys for x in xs if geom.contains(Point(float(x), float(y)))]
    if not found:
        p = geom.representative_point()
        found = [(p.x, p.y)]
    pts = np.asarray(found, dtype=float)
    vals = np.asarray(value_at(field, grid, pts[:, 0], pts[:, 1]), dtype=float)
    return bool(np.any(pm.inside_feature(vals, level)))


def _assist_polygons(assists: Sequence[Shapely], layer: int, dtype: int) -> list[Polygon]:
    out: list[Polygon] = []
    for geom in assists:
        out.extend(Polygon.from_shapely(geom, layer, dtype))
    return out


def _filter_candidate(main_polys: list[Polygon], assists: list[Shapely], extra: Sequence[Polygon],
                      target: Sequence[Polygon], pm: ProcessModel, opts: OPCOptions, layer: int, dtype: int,
                      points: np.ndarray, normals: np.ndarray):
    """Drop assists that print, then measure the surviving mask. Returns (stats, kept_assists, assist_polys)."""
    kept = list(assists)
    for _ in range(4):
        assist_polys = _assist_polygons(kept, layer, dtype)
        mask = list(main_polys) + assist_polys + list(extra)
        stats, field, level, grid = _evaluate(mask, target, pm, opts, points, normals)
        remaining = [g for g in kept if not _prints(g, field, level, grid, pm)]
        if len(remaining) == len(kept):
            return stats, kept, assist_polys
        kept = remaining
    assist_polys = _assist_polygons(kept, layer, dtype)
    stats, _, _, _ = _evaluate(list(main_polys) + assist_polys + list(extra), target, pm, opts, points, normals)
    return stats, kept, assist_polys


# ------------------------------------------------------------------------------------------------ driver
def _choose_best(m: np.ndarray, grid: Grid, target_union: Shapely, io: InverseOptions, layer: int, dtype: int,
                 extra: Sequence[Polygon], polys: Sequence[Polygon], pm: ProcessModel, opts: OPCOptions,
                 points: np.ndarray, normals: np.ndarray):
    """Binarise at every threshold candidate, clean, and return the candidate with the smallest printed EPE."""
    chosen = None
    for threshold in THRESHOLD_CANDIDATES:
        main_polys, assists = _binarize(m, grid, target_union, io, threshold, layer, dtype)
        if not main_polys:
            continue
        stats, _kept, assist_polys = _filter_candidate(main_polys, assists, extra, polys, pm, opts, layer, dtype,
                                                       points, normals)
        key = (stats["rms"], stats["max"])
        if chosen is None or key < chosen[0]:
            chosen = (key, main_polys, assist_polys, stats)
    return chosen


def _probe_rms(m: np.ndarray, grid: Grid, target_union: Shapely, io: InverseOptions, layer: int, dtype: int,
               extra: Sequence[Polygon], polys: Sequence[Polygon], pm: ProcessModel, opts: OPCOptions,
               points: np.ndarray, normals: np.ndarray) -> float | None:
    """Cheap early-stop probe: printed EPE rms of the fixed ``PROBE_THRESHOLD`` candidate (None if empty)."""
    main_polys, assists = _binarize(m, grid, target_union, io, PROBE_THRESHOLD, layer, dtype)
    if not main_polys:
        return None
    stats, _kept, _assist_polys = _filter_candidate(main_polys, assists, extra, polys, pm, opts, layer, dtype,
                                                    points, normals)
    return float(stats["rms"])


def _finalize(chosen, extra: Sequence[Polygon], polys: Sequence[Polygon], pm: ProcessModel, opts: OPCOptions,
              points: np.ndarray, normals: np.ndarray):
    """Add the fixed bars back, re-check them against the chosen mask, and measure the reported EPE."""
    _key, main_polys, assist_polys, _stats = chosen
    after, field, level, eval_grid = _evaluate(list(main_polys) + list(assist_polys) + list(extra), polys, pm, opts,
                                               points, normals)
    kept_extra = list(extra)
    if kept_extra:
        kept_extra = [bar for bar in kept_extra if not _prints(bar.to_shapely(), field, level, eval_grid, pm)]
        if len(kept_extra) != len(extra):
            after, _, _, _ = _evaluate(list(main_polys) + list(assist_polys) + kept_extra, polys, pm, opts,
                                       points, normals)
    return list(main_polys), list(assist_polys), kept_extra, after


def ilt_opc(target: Sequence[Polygon], pm: ProcessModel, opts: OPCOptions) -> OPCResult:
    """Pixel-based inverse OPC with the ILT preset, best-iterate selection and mask clean-up."""
    polys = list(target)
    io = opts.inverse
    layer, dtype = polys[0].layer, polys[0].datatype

    srafs: list[Polygon] = []
    if "sraf" in opts.stages:
        from ..kernel.opc.sraf import sraf_stage
        srafs = list(sraf_stage(polys, pm, opts))
    extra = list(srafs)

    grid = Grid.from_bbox(bbox_of(polys + extra), io.pixel, pm.margin)
    prob = InverseProblem(polys, pm, io, grid, extra)
    fl = fragment_polygons(polys, opts.fragments)
    points, normals = fl.midpoints(), fl.normals()
    target_union = unary_union([p.to_shapely() for p in polys])

    cov0 = prob.d
    if io.init == "blurred":
        cov0 = ndimage.gaussian_filter(cov0, 0.5 * pm.imager.wavelength / pm.imager.na / grid.pixel * 0.35)
    m0 = np.clip(0.04 + 0.92 * cov0, 0.02, 0.98)
    theta = np.arccos(2.0 * m0 - 1.0)
    mom1, mom2 = np.zeros_like(theta), np.zeros_like(theta)
    b1, b2, eps = 0.9, 0.999, 1e-8

    log: list[dict[str, Any]] = []
    best: tuple[float, float, np.ndarray] | None = None
    best_it = 0
    tol = float(getattr(io, "tol", ILT_DEFAULTS.tol))
    min_tol_iter = min(io.iterations, max(4, io.iterations // 4))
    last_probe_it = min_tol_iter - CHECK_EVERY
    last_probed_best = -1
    picked = None
    for it in range(io.iterations + 1):
        frac = it / max(1, io.iterations)
        gamma = io.gamma_binary * (1.0 + 19.0 * frac * frac)
        cost, grad, intensity, _m = prob.cost_grad(theta, gamma, io.tv)
        epe = measure_epe(intensity, prob.thr, grid, points, normals, pm.inside_feature, opts.model.search)
        st = epe_stats(epe)
        log.append({"stage": "inverse", "iter": it, "rms": st["rms"], "max": st["max"], "cost": float(cost)})
        if best is None or (st["rms"], st["max"]) < (best[0], best[1]):
            best = (st["rms"], st["max"], theta.copy())
            best_it = it
        if opts.progress is not None and opts.progress("inverse", it, st["rms"], st["max"]) is False:
            log[-1]["stop"] = "cancelled"
            break
        if it == io.iterations:
            break
        if (tol > 0.0 and it >= min_tol_iter and it - last_probe_it >= CHECK_EVERY
                and best_it != last_probed_best):
            m_try = 0.5 * (1.0 + np.cos(best[2]))
            probe = _probe_rms(m_try, grid, target_union, io, layer, dtype, extra, polys, pm, opts, points, normals)
            last_probe_it = it
            last_probed_best = best_it
            if probe is not None and probe < tol:
                trial = _choose_best(m_try, grid, target_union, io, layer, dtype, extra, polys, pm, opts,
                                     points, normals)
                if trial is not None:
                    mp, ap, kept_extra, af = _finalize(trial, extra, polys, pm, opts, points, normals)
                    if af["rms"] < tol:                      # the returned mask, not just the probe, must pass
                        picked = (mp, ap, kept_extra, af)
                        log[-1]["stop"] = "tol"
                        break
        lr = io.step * (0.05 + 0.95 * math.exp(-3.0 * frac))
        mom1 = b1 * mom1 + (1.0 - b1) * grad
        mom2 = b2 * mom2 + (1.0 - b2) * grad * grad
        theta = theta - lr * (mom1 / (1.0 - b1 ** (it + 1))) / (np.sqrt(mom2 / (1.0 - b2 ** (it + 1))) + eps)

    before, _, _, _ = _evaluate(polys + extra, polys, pm, opts, points, normals)
    if picked is None:
        assert best is not None
        m_best = 0.5 * (1.0 + np.cos(best[2]))
        trial = _choose_best(m_best, grid, target_union, io, layer, dtype, extra, polys, pm, opts, points, normals)
        if trial is None:
            raise ValueError("inverse OPC produced no mask polygons; check the target and min_feature")
        picked = _finalize(trial, extra, polys, pm, opts, points, normals)
    main_polys, assist_polys, kept_extra, after = picked
    if "stop" not in log[-1]:
        # ``tol`` always means the reported printed EPE rms is strictly below the threshold.
        log[-1]["stop"] = "tol" if (tol > 0.0 and float(after["rms"]) < tol) else "max_iter"
    all_srafs = assist_polys + kept_extra

    lib = Library(name="OPC")
    cell = lib.new_cell("OPC_TOP")
    cell.add(main_polys)
    cell.add(all_srafs)
    return OPCResult(
        polygons=main_polys,
        srafs=all_srafs,
        log=log,
        epe_before=before,
        epe_after=after,
        library=lib,
        mrc=mrc_check(main_polys + all_srafs, opts.mrc.min_width, opts.mrc.min_space),
        stage_used="inverse",
    )
