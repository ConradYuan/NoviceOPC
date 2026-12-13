"""Preview layer: block rasterisation, incremental frames, fragment <-> screen mapping."""
from __future__ import annotations

import subprocess
import sys

import numpy as np
import pytest

from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.optics import Grid, Imager, Source, rasterize_coverage
from noviceopc.kernel.resist import ConstantThreshold
from noviceopc.preview import (
    DRAFT,
    HIGH,
    STANDARD,
    PreviewEngine,
    ViewTransform,
    drag_delta,
    edge_profile,
    fragment_segments,
    hit_test,
    rasterize_block,
)


def _grid() -> Grid:
    return Grid.from_bbox((-200.0, -300.0, 200.0, 300.0), 8.0, 64.0)


def _engine(quality=STANDARD) -> PreviewEngine:
    target = [rectangle(-100.0, -200.0, -20.0, 200.0), rectangle(20.0, -200.0, 100.0, 200.0)]
    imager = Imager(193.0, 0.75, Source.conventional(0.5), kernel_nm=320.0)
    return PreviewEngine(target, imager, ConstantThreshold(0.3), pixel=8.0, margin=200.0, quality=quality)


# ------------------------------------------------------------------------------------------------ rasterisation
def test_rasterize_block_matches_full_rasterisation():
    polys = [rectangle(-100.0, -200.0, -20.0, 200.0), rectangle(20.0, -200.0, 100.0, 200.0),
             rectangle(-20.0, -20.0, 20.0, 60.0)]
    g = _grid()
    full = rasterize_coverage(polys, g, supersample=4)
    for (i0, i1, j0, j1) in [(0, g.nx, 0, g.ny), (10, 40, 20, 70), (30, 34, 55, 59), (0, 0, 0, 0)]:
        blk = rasterize_block(polys, g, i0, i1, j0, j1, supersample=4)
        assert blk.shape == (j1 - j0, i1 - i0)
        assert np.allclose(blk, full[j0:j1, i0:i1], atol=1e-12)


def test_rasterize_block_of_empty_block_is_empty():
    blk = rasterize_block([rectangle(-100.0, -200.0, -20.0, 200.0)], _grid(), 5, 5, 5, 5)
    assert blk.shape == (0, 0)


# ------------------------------------------------------------------------------------------------ incremental frames
def test_incremental_frame_equals_full_frame():
    eng = _engine()
    eng.render()
    idx = int(np.argmin(np.abs(eng.fl.midpoints()[:, 1])))
    eng.set_delta(idx, 8.0)
    inc = eng.render()
    assert inc.block is not None and inc.block != (0, 0, 0, 0)
    eng.invalidate()
    full = eng.render()
    assert full.block is None
    assert np.allclose(inc.aerial, full.aerial, atol=1e-12)
    assert np.allclose(inc.epe, full.epe, atol=1e-12)


def test_unchanged_mask_skips_rasterisation():
    eng = _engine()
    eng.render()
    assert eng.render().block == (0, 0, 0, 0)


def test_quality_switch_forces_full_frame():
    eng = _engine(DRAFT)
    eng.render()
    assert eng.quality is DRAFT
    eng.set_quality(HIGH)
    assert eng.quality is HIGH
    assert eng.render().block is None


def test_epe_is_measured_at_the_target_edge():
    eng = _engine()
    frame = eng.render()
    assert frame.epe.shape == (len(eng.fl.frags),)
    assert np.isfinite(frame.epe).all()


# ------------------------------------------------------------------------------------------------ mapping
def test_view_transform_round_trip_and_y_flip():
    view = ViewTransform(2.0, (0.0, 0.0), (100.0, 100.0))
    pts = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 20.0], [-5.0, -7.5]])
    scr = view.to_screen(pts)
    assert np.allclose(scr[1], (120.0, 100.0))
    assert np.allclose(scr[2], (120.0, 60.0))                  # +y world is up on screen
    assert np.allclose(view.to_world(scr), pts)


def test_fragment_segments_follow_the_deltas():
    eng = _engine()
    seg0 = fragment_segments(eng.fl, eng.deltas)
    assert seg0.shape == (len(eng.fl.frags), 2, 2)
    i = 3
    eng.set_delta(i, 12.0)
    seg1 = fragment_segments(eng.fl, eng.deltas)
    n = eng.fl.normals()[i]
    assert np.allclose(seg1[i] - seg0[i], 12.0 * n)
    assert np.allclose(seg1[np.arange(len(seg1)) != i], seg0[np.arange(len(seg0)) != i])


def test_hit_test_picks_the_grabbed_fragment():
    eng = _engine()
    view = ViewTransform(1.5, (0.0, 0.0), (400.0, 300.0))
    seg = fragment_segments(eng.fl, eng.deltas)
    for i in (0, len(seg) // 2, len(seg) - 1):
        mid = view.to_screen(seg[i].mean(axis=0))
        assert hit_test(seg, view, mid) == i
    assert hit_test(seg, view, (5.0, 5.0)) is None


def test_drag_delta_sign():
    view = ViewTransform(2.0, (0.0, 0.0), (100.0, 100.0))
    assert drag_delta(view, (1.0, 0.0), (100.0, 100.0), (110.0, 100.0)) == pytest.approx(5.0)
    assert drag_delta(view, (0.0, 1.0), (100.0, 100.0), (100.0, 90.0)) == pytest.approx(5.0)   # screen y is flipped
    assert drag_delta(view, (-1.0, 0.0), (100.0, 100.0), (110.0, 100.0)) == pytest.approx(-5.0)
    assert drag_delta(view, (1.0, 0.0), (100.0, 100.0), (100.0, 100.0)) == pytest.approx(0.0)


# ------------------------------------------------------------------------------------------------ the edge profile
def test_edge_profile_reproduces_the_engine_epe():
    """The inspector explains a fragment with this cut, so the number it reads off has to be the engine's own EPE."""
    eng = _engine()
    frame = eng.render()
    midpoints, normals = eng.fl.midpoints(), eng.fl.normals()
    for i in range(len(frame.epe)):
        profile = edge_profile(frame.field, frame.level, frame.grid, midpoints[i], normals[i], eng.deltas[i])
        assert profile.epe_nm == pytest.approx(float(frame.epe[i]), abs=1e-6)
        assert profile.margin == pytest.approx(profile.at_edge - frame.level)


def test_edge_profile_is_sampled_along_the_normal_around_the_drawn_edge():
    eng = _engine()
    frame = eng.render()
    midpoints, normals = eng.fl.midpoints(), eng.fl.normals()
    profile = edge_profile(frame.field, frame.level, frame.grid, midpoints[0], normals[0], 12.0, half_width_nm=40.0)
    assert profile.offsets[0] == pytest.approx(-40.0)
    assert profile.offsets[-1] == pytest.approx(40.0)
    assert profile.delta_nm == 12.0
    assert len(profile.offsets) == len(profile.field)
    assert np.all(np.diff(profile.offsets) > 0.0)


def test_edge_profile_reports_no_edge_when_nothing_prints_there():
    """A level no sample reaches has no crossing: the caller gets None, not a saturated number."""
    eng = _engine()
    frame = eng.render()
    profile = edge_profile(frame.field, 5.0, frame.grid, eng.fl.midpoints()[0], eng.fl.normals()[0])
    assert profile.epe_nm is None and profile.slope == 0.0


# ------------------------------------------------------------------------------------------------ packaging
def test_preview_does_not_import_qt():
    code = "import noviceopc.preview, sys; print('PySide6' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


# ------------------------------------------------------------------------------------------------ assist features
def test_assists_join_the_mask_but_not_the_fragments():
    """A SRAF is chrome in the mask and nothing else: no fragments, no EPE, but the field has to hold it."""
    target = [rectangle(-100.0, -200.0, -20.0, 200.0), rectangle(20.0, -200.0, 100.0, 200.0)]
    imager = Imager(193.0, 0.75, Source.conventional(0.5), kernel_nm=320.0)
    bar = rectangle(-176.0, -200.0, -140.0, 200.0)
    plain = PreviewEngine(target, imager, ConstantThreshold(0.3), pixel=8.0, margin=200.0)
    withbar = PreviewEngine(target, imager, ConstantThreshold(0.3), pixel=8.0, margin=200.0, assists=[bar])

    assert len(withbar.fl.frags) == len(plain.fl.frags)                 # nothing to drag on an assist
    assert len(withbar.render().epe) == len(plain.render().epe)         # and nothing measured on it
    assert len(withbar.render().mask) == len(plain.render().mask) + 1   # but it is in the mask
    assert withbar.grid.nx > plain.grid.nx                              # the field grew to contain it

    withbar.set_target(target)                                          # no assists argument: keep the bars
    assert withbar.assists and withbar.grid.nx > plain.grid.nx
    withbar.set_target(target, [])
    assert not withbar.assists and withbar.grid.nx == plain.grid.nx


# ------------------------------------------------------------------------------------------------ the cut width
def test_the_cut_is_wide_enough_for_the_number_it_explains():
    """A cut narrower than the EPE it must show reports "no edge" for an edge the engine found, so it follows the
    engine's own search window: never narrower than that number, never wider than the window."""
    from noviceopc.preview import cut_width

    assert cut_width(10.0, 150.0) == 90.0          # an ordinary edge keeps the compact default
    assert cut_width(60.0, 150.0) == 90.0
    assert cut_width(100.0, 150.0) == 120.0        # widened to hold the crossing plus a margin
    assert cut_width(149.0, 150.0) == 150.0
    assert cut_width(150.0, 150.0) == 150.0        # saturated at the search limit: show the window that was searched
    assert cut_width(-149.0, 150.0) == 150.0       # the sign does not change the width
