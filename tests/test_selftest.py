"""The selftest's own measurements: the oracle is exact, the tiers trade accuracy, the field has to be wide enough.

These are the numbers the README quotes, so they are pinned here rather than in prose. The full checks run in seconds;
the ones here use small fields so the suite stays fast."""
from __future__ import annotations

import math

from noviceopc.cli.selftest import (
    LAMBDA,
    NA,
    _truncation_patterns,
    check_defocus_sign,
    check_defocus_symmetry,
    check_kernel_truncation,
    check_margin_adequacy,
    folding_error,
    padded_reference,
    truncation_error,
)
from noviceopc.kernel.geometry import bbox_of, rectangle
from noviceopc.kernel.optics import Source

PIXEL = 8.0
PITCH = 8.0 * LAMBDA / NA          # 1143.7 nm: one kernel domain, the optical interaction range


def test_the_abbe_oracle_is_reproduced_at_full_energy():
    """With every eigenvalue kept, SOCS must equal the direct summation: that is what makes the rest an error bar."""
    pattern = _truncation_patterns(48, PIXEL)["random 50%"]
    high, rms, _kernels = truncation_error(pattern, PIXEL, Source.annular(0.6, 0.8), 1.0)
    assert high < 1e-9 and rms < 1e-9


def test_keeping_more_of_the_eigenvalue_sum_reduces_the_error():
    # 64 px: below that the frequency lattice is so coarse that even 0.90 keeps every eigenvalue that matters.
    pattern = _truncation_patterns(64, PIXEL)["grating 1:1"]
    errors = [truncation_error(pattern, PIXEL, Source.conventional(0.5), energy)[0]
              for energy in (0.90, 0.95, 0.99)]
    assert errors[0] > errors[1] > errors[2] > 0.0
    assert errors[2] < 5e-3                       # the fine tier stays well inside a percent


def test_a_coherent_source_has_rank_one_and_loses_nothing():
    """One eigenvalue is the whole sum: no tier can truncate it, which is the control for the measurement itself."""
    pattern = _truncation_patterns(64, PIXEL)["grating 1:1"]
    for energy in (0.90, 0.95, 0.99):
        high, _rms, kernels = truncation_error(pattern, PIXEL, Source.conventional(0.0), energy)
        assert kernels == 1 and high < 1e-12


def _three_lines():
    polys = [rectangle(x - 45.0, -300.0, x + 45.0, 300.0) for x in (-300.0, 0.0, 300.0)]
    return polys, bbox_of(polys)


def test_the_periodic_wrap_error_falls_as_the_field_grows():
    polys, bbox = _three_lines()
    reference = padded_reference(polys, bbox, 16.0, 480.0, PITCH)
    errors = [folding_error(polys, bbox, 16.0, margin, reference, PITCH) for margin in (0.0, 96.0, 480.0)]
    assert errors[0] > 1e-2                       # no margin: the wrap is most of the picture
    assert errors[0] > errors[1] > errors[2]
    assert errors[2] < 1e-6                       # a field and a half wide is already exact


def test_both_measurements_report_a_table_and_a_verdict():
    ok, detail, table = check_kernel_truncation(n=32, pixel=PIXEL)
    assert ok and "draft" in table and "high" in table
    assert table.count("\n") > 3                  # header, rule, and a row per source and tier
    assert "worst" in detail

    ok, detail, table = check_margin_adequacy(pixel=16.0)
    assert ok and "note" in table and "preset" in detail
    assert "margin_for floor" in table and "preset margin 480" in table


# ------------------------------------------------------------------------------------------------ defocus sign
def test_a_quadrature_phase_is_what_breaks_defocus_symmetry():
    """I(-z) = I(+z; t*) is an identity: a real transmission (binary, 6 % attPSM -- -0.245 is real -- alternating
    PSM) is exactly symmetric, so no 0/180-degree phase mask can reveal the sign of z."""
    from noviceopc.cli.selftest import _phase_mask, defocus_asymmetry
    from noviceopc.kernel.optics import Source

    source = Source.annular(0.6, 0.8)
    for kind in ("binary", "att6", "alt"):
        assert defocus_asymmetry(_phase_mask(48, kind), 8.0, 60.0, source) < 1e-12
    assert defocus_asymmetry(_phase_mask(48, "quad"), 8.0, 60.0, source) > 1e-2


def test_the_defocus_sign_is_the_one_of_fresnel_propagation():
    ok, detail = check_defocus_sign()
    assert ok, detail
    assert "Fresnel(+z)" in detail and "Fresnel(-z)" in detail


def test_the_defocus_checks_report_their_verdicts():
    ok, detail, table = check_defocus_symmetry()
    assert ok and "attPSM" in table and "90 deg" in table
    assert "symmetric" in detail


def test_a_phase_mask_is_built_the_way_the_checks_assume():
    from noviceopc.cli.selftest import _phase_mask

    att = _phase_mask(48, "att6")
    assert att.dtype == complex and att.shape == (48, 48)
    assert {round(v.real, 6) for v in att[0]} == {1.0, round(-math.sqrt(0.06), 6)}   # real: an attenuator, not a phase
    quad = _phase_mask(48, "quad")
    assert any(v.imag != 0.0 for v in quad[0])                                       # complex: the probe that can see z
