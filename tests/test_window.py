"""The process window: CD measurement, the dose/defocus scan, and what the numbers have to obey.

The physics can be checked without a reference tool: dose must thin the printed line, defocus must hurt it
symmetrically (a real mask gives I(+z) == I(-z)), and MEEF must be above one because the print amplifies mask errors."""
from __future__ import annotations

import pytest

from noviceopc.preview import STANDARD, Probe, cd_along, default_probe, drawn_cd, mef, scan
from noviceopc.process import case_by_key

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
