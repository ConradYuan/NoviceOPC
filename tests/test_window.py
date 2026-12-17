"""The process window: CD measurement, the dose/defocus scan, and what the numbers have to obey.

The physics can be checked without a reference tool: dose must thin the printed line, defocus must hurt it
symmetrically (a real mask gives I(+z) == I(-z)), and MEEF must be above one because the print amplifies mask errors."""
from __future__ import annotations

from dataclasses import replace

import pytest

from noviceopc.preview import (
    STANDARD,
    Point,
    Probe,
    Scan,
    Spec,
    cd_along,
    default_probe,
    drawn_cd,
    engine_for,
    mef,
    scan,
)
from noviceopc.preview.window import near
from noviceopc.process import case_by_key, resist_threshold

DOSES = (0.96, 1.00, 1.04)
FOCUS = (-25.0, 0.0, 25.0)


def _scan(key: str, doses=DOSES, focus=FOCUS):
    case = case_by_key(key)
    return scan(case.recipe, case.target(), doses=doses, defocuses=focus, quality=STANDARD)


def test_drawn_cd_is_the_width_on_the_layout():
    case = case_by_key("isolated_line")
    assert drawn_cd(case.target(), Probe(0.0, 0.0)) == pytest.approx(90.0, abs=1e-6)
    assert drawn_cd(case.target(), Probe(500.0, 0.0)) is None          # nothing drawn out there


def test_more_dose_prints_a_thinner_line():
    result = _scan("isolated_line")
    cds = [result.cd(dose, 0.0) for dose in DOSES]
    assert None not in cds
    assert cds[0] > cds[1] > cds[2]


def test_the_print_is_symmetric_in_defocus():
    """A real mask gives I(+z) == I(-z), so the CD has to come back the same on both sides of focus."""
    result = _scan("isolated_line")
    plus, minus = result.cd(1.0, 25.0), result.cd(1.0, -25.0)
    assert plus is not None and minus is not None
    assert plus == pytest.approx(minus, abs=1e-9)


def test_partial_coherence_prints_wider_than_drawn():
    """The dense case is the teaching point: neighbours add light, the line prints wider than 90 nm."""
    result = _scan("dense_lines")
    assert result.spec.cd_nominal > result.drawn_cd_nm


def test_the_window_brackets_the_nominal_dose():
    result = _scan("dense_lines", focus=(-50.0, -25.0, 0.0, 25.0, 50.0))
    window = result.window()
    assert window.dof_nm is not None and window.dof_nm > 0
    assert window.el_pct is not None and window.el_pct > 0
    assert window.area_pct_nm is not None and window.area_pct_nm > 0
    assert any(row.defocus_nm == 0.0 and row.dose_lo is not None and row.dose_lo < 1.0 < row.dose_hi
               for row in window.rows)


def test_a_tighter_spec_gives_a_smaller_window():
    case = case_by_key("dense_lines")
    loose = scan(case.recipe, case.target(), doses=DOSES, defocuses=FOCUS, quality=STANDARD, tol_pct=20.0)
    tight = scan(case.recipe, case.target(), doses=DOSES, defocuses=FOCUS, quality=STANDARD, tol_pct=5.0)
    assert tight.window().dof_nm <= loose.window().dof_nm


def test_mef_amplifies_mask_errors():
    case = case_by_key("isolated_line")
    value = mef(case.recipe, case.target(), Probe(0.0, 0.0), quality=STANDARD)
    assert value is not None
    assert value > 1.0


def test_a_probe_in_a_gap_says_where_to_measure():
    case = case_by_key("line_end")                 # the layout centre is the 120 nm gap
    with pytest.raises(ValueError, match="--probe"):
        scan(case.recipe, case.target(), doses=DOSES, defocuses=FOCUS, quality=STANDARD)


def test_cd_is_not_measured_where_nothing_prints():
    case = case_by_key("isolated_line")
    from noviceopc.preview.window import _aerial, _prepare
    grid, tmap = _prepare(case.recipe, case.target(), STANDARD)
    aerial = _aerial(case.recipe, tmap, grid, 0.0, STANDARD)
    far = Probe(0.0, 2000.0)                       # outside the printed line
    assert cd_along(aerial, case.recipe.threshold(), grid, far, case.recipe.tone) is None
    assert default_probe(case.target()).x == pytest.approx(0.0)


def test_rows_that_share_no_dose_do_not_share_a_window():
    """Each row can have an in-spec interval and still not belong to the same window: no single dose works at both."""
    spec = Spec(100.0, 5.0)                                   # 95..105 nm
    points = (                                                # in spec near dose 1 at z=0, near 1.03 at z=25
        Point(0.99, 0.0, 100.5), Point(1.00, 0.0, 100.0),
        Point(1.03, 25.0, 100.0), Point(1.04, 25.0, 100.5),
    )
    result = Scan(Probe(0.0, 0.0), (0.99, 1.0, 1.03, 1.04), (0.0, 25.0), points, 90.0, spec, "clear_field")

    window = result.window()

    assert window.rows[0].dose_lo is not None and window.rows[1].dose_lo is not None   # both rows in spec
    assert window.dof_nm == 0.0                               # ... but at disjoint doses, so no shared window
    assert len(window.blocks) == 2                            # and the picture may not bridge the gap either


def test_clipped_means_the_scanned_range_ended_not_that_a_point_did():
    """dense_lines at +-75 nm has doses it cannot measure; that must not be reported as the scan range clamping."""
    spec = Spec(100.0, 5.0)                                   # 95..105 nm
    doses = (0.96, 1.00, 1.02, 1.04)
    points = (                                                # 0.96 unmeasurable, 0.99 and 1.02 in spec, 1.04 out
        Point(0.96, 0.0, None), Point(1.00, 0.0, 101.0), Point(1.02, 0.0, 99.0), Point(1.04, 0.0, 90.0),
    )
    result = Scan(Probe(0.0, 0.0), doses, (0.0,), points, 90.0, spec, "clear_field")

    row = result.window().rows[0]

    assert row.dose_lo == pytest.approx(1.0) and row.dose_hi > 1.02
    assert not row.clipped                     # the low end stopped at an unmeasurable dose, not the scan edge
    assert near(row.dose_lo, 1.0)


def test_clipped_is_set_when_the_interval_reaches_the_scan_edge():
    spec = Spec(100.0, 5.0)
    points = (Point(0.96, 0.0, 101.0), Point(1.00, 0.0, 99.0), Point(1.04, 0.0, 90.0))
    result = Scan(Probe(0.0, 0.0), (0.96, 1.0, 1.04), (0.0,), points, 90.0, spec, "clear_field")

    row = result.window().rows[0]

    assert row.clipped and row.dose_lo == pytest.approx(0.96)


def test_lookups_tolerate_a_dose_computed_in_floating_point():
    spec = Spec(100.0, 5.0)
    points = (Point(0.96, 0.0, 100.0), Point(1.00, 0.0, 99.0))
    result = Scan(Probe(0.0, 0.0), (0.96, 1.0), (0.0, 25.0), points, 90.0, spec, "clear_field")

    assert result.cd(0.9 + 0.06, 0.0) == pytest.approx(100.0)      # 0.9 + 0.06 is not exactly 0.96
    assert result.bossung()[0.96 + 1e-12] is not None
    assert (0.96 + 1e-12) in result.bossung()                      # __contains__ has to agree with __getitem__


def test_mef_refuses_a_bias_that_bridges_the_neighbours():
    """A +-5 % bias is a measurement; a bias wider than half the space is a different layout, and must not pass."""
    case = case_by_key("dense_lines")
    assert mef(case.recipe, case.target(), quality=STANDARD, delta_nm=60.0) is None


def test_assist_bars_are_in_the_mask_but_are_not_the_target():
    """The window asks how the process holds the main feature: the bars change the print, and nothing else."""
    from noviceopc.kernel.geometry import rectangle

    case = case_by_key("isolated_line")
    target = case.target()
    bare = scan(case.recipe, target, doses=(1.0,), defocuses=(0.0,), quality=STANDARD)
    bar = rectangle(-185.0, -400.0, -145.0, 400.0)          # 100 nm from the drawn edge
    withbar = scan(case.recipe, target, doses=(1.0,), defocuses=(0.0,), quality=STANDARD, assists=[bar])

    assert withbar.probe == bare.probe                      # the bar cannot move the probe
    assert withbar.drawn_cd_nm == pytest.approx(bare.drawn_cd_nm)     # nor the width "as drawn"
    # The bar pulls light away from the edge, so the line prints measurably thinner: ~4.5 nm at 100 nm here. The
    # exact number is optics, so the test only pins the sign and that it is not a rounding-level change.
    assert withbar.spec.cd_nominal < bare.spec.cd_nominal - 2.0
    assert withbar.cd(1.0, 0.0) == pytest.approx(withbar.spec.cd_nominal)

    mef_bare = mef(case.recipe, target, quality=STANDARD, delta_nm=5.0)
    mef_bar = mef(case.recipe, target, quality=STANDARD, delta_nm=5.0, assists=[bar])
    assert mef_bar is not None and mef_bare is not None
    assert mef_bar != pytest.approx(mef_bare, abs=1e-3)     # the bar changes the amplification, so MEEF moves


def test_a_defocused_scan_point_and_the_canvas_share_one_threshold():
    """The Bossung curve is measured with the nominal-focus anchor; printing the canvas at that defocus has to use
    that same anchor and measure the same CD, or clicking a point would show a different process."""
    case = case_by_key("dense_lines")
    result = scan(case.recipe, case.target(), doses=(1.0,), defocuses=(0.0, 60.0), quality=STANDARD)
    point = next(p for p in result.points if p.defocus_nm == 60.0)
    assert point.cd_nm is not None

    defocused = replace(case.recipe, optics=replace(case.recipe.optics, defocus_nm=60.0))
    engine = engine_for(case.target(), defocused, STANDARD)
    frame = engine.render()
    assert resist_threshold(engine.pm) == pytest.approx(case.recipe.threshold())
    assert frame.level == pytest.approx(case.recipe.threshold())
    canvas_cd = cd_along(frame.aerial, frame.level, frame.grid, result.probe, case.recipe.tone)
    assert canvas_cd == pytest.approx(point.cd_nm, abs=0.2)
