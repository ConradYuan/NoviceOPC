"""Illumination sources: the kernel's four shapes kept intact, the extended shapes, parsing and the CLI override."""
from __future__ import annotations

import json
import math

import numpy as np
import pytest

from noviceopc.kernel.optics import Imager
from noviceopc.kernel.optics import Source as KernelSource
from noviceopc.process import node_by_key, node_matching
from noviceopc.process.source import (
    KINDS,
    PIXEL_N,
    Source,
    as_source,
    default_pixels,
    parse_spec,
    signature,
    source_text,
)


def _grid(n: int = 121):
    axis = np.linspace(-1.0, 1.0, n)
    return np.meshgrid(axis, axis)


def _point(radius: float, angle_deg: float) -> tuple[float, float]:
    angle = math.radians(angle_deg)
    return radius * math.cos(angle), radius * math.sin(angle)


@pytest.mark.parametrize("source", [
    KernelSource.conventional(0.6),
    KernelSource.annular(0.5, 0.8),
    KernelSource.dipole(0.4, 0.9, 25.0, "y"),
    KernelSource.quasar(0.5, 0.85, 40.0),
])
def test_kernel_kinds_keep_the_kernel_numbers(source):
    extended = as_source(source)
    sx, sy = _grid(65)
    assert np.array_equal(extended(sx, sy), source(sx, sy))
    assert extended.sigma_max == source.sigma_max
    assert extended == source and source == extended           # equality works from either side
    assert signature(extended) == signature(source)


def test_poles_and_rings_orient_as_named():
    cquad = Source.cquad(0.6, 0.9, opening_deg=20.0, rotate_deg=0.0)
    quasar = Source.quasar(0.6, 0.9, opening_deg=20.0, rotate_deg=45.0)
    dipole_y = Source.dipole(0.4, 0.9, opening_deg=30.0, orientation="y")

    assert cquad(*_point(0.75, 0.0)) == 1.0
    assert cquad(*_point(0.75, 90.0)) == 1.0
    assert cquad(*_point(0.75, 45.0)) == 0.0
    assert quasar(*_point(0.75, 45.0)) == 1.0
    assert quasar(*_point(0.75, 45.0 + 90.0)) == 1.0
    assert quasar(*_point(0.75, 0.0)) == 0.0
    assert dipole_y(*_point(0.7, 90.0)) == 1.0
    assert dipole_y(*_point(0.7, 0.0)) == 0.0


def test_multipole_and_five_pole_add_poles_and_a_centre():
    six = Source.multipole(0.5, 0.9, opening_deg=24.0, poles=6, rotate_deg=0.0)
    for k in range(6):
        assert six(*_point(0.7, 60.0 * k)) == 1.0
        assert six(*_point(0.7, 60.0 * k + 30.0)) == 0.0
    assert six(0.0, 0.0) == 0.0

    five = Source.pentapole(0.5, 0.9, opening_deg=24.0, rotate_deg=0.0, center_sigma=0.25)
    assert five(0.0, 0.0) == 1.0
    assert five(*_point(0.2, 0.0)) == 1.0
    assert five(*_point(0.7, 0.0)) == 1.0
    assert five(*_point(0.7, 45.0)) == 0.0
    assert five.sigma_max == 0.9


def test_gaussian_and_elliptical_and_pixel_shapes():
    gauss = Source.gaussian(0.25)
    assert gauss(0.0, 0.0) == pytest.approx(1.0)
    assert gauss(0.25, 0.0) == pytest.approx(math.exp(-0.5))
    assert gauss(0.70, 0.0) > 0.0 and gauss(0.80, 0.0) == 0.0
    assert gauss.sigma_max == pytest.approx(0.75)

    ellipse = Source.elliptical(0.0, 0.8, aspect=0.5, rotate_deg=0.0)
    assert ellipse(0.75, 0.0) == 1.0
    assert ellipse(0.0, 0.35) == 1.0
    assert ellipse(0.0, 0.5) == 0.0
    assert ellipse.sigma_max == pytest.approx(0.8)
    rotated = Source.elliptical(0.0, 0.8, aspect=0.5, rotate_deg=90.0)
    assert rotated(0.0, 0.7) == 1.0 and rotated(0.7, 0.0) == 0.0

    pixels = list(default_pixels())
    assert len(pixels) == PIXEL_N * PIXEL_N and sum(pixels) > 0
    pixels[-1] = 1.0                                   # a corner cell: inside the grid, outside the pupil
    pixel = Source.pixel(tuple(pixels))
    assert pixel.sigma_max == 1.0
    cx = -1.0 + (PIXEL_N - 0.5) * 2.0 / PIXEL_N
    lit = next((i, j) for j in range(PIXEL_N) for i in range(PIXEL_N)
               if default_pixels()[j * PIXEL_N + i] > 0 and math.hypot(-1 + (i + 0.5) * 2 / PIXEL_N,
                                                                       -1 + (j + 0.5) * 2 / PIXEL_N) < 0.6)
    px = -1.0 + (lit[0] + 0.5) * 2.0 / PIXEL_N
    py = -1.0 + (lit[1] + 0.5) * 2.0 / PIXEL_N
    assert pixel(px, py) == 1.0
    assert pixel(cx, cx) == 0.0                        # outside sigma = 1: masked even if the grid says one


SPECS = {
    "conventional": "conventional:sigma=0.5",
    "annular": "annular:sigma_in=0.5,sigma_out=0.8",
    "dipole": "dipole:sigma_in=0.4,sigma_out=0.9,opening=25,orientation=y",
    "quasar": "quasar:sigma_in=0.5,sigma_out=0.9,opening=30,rotate=45",
    "cquad": "cquad:sigma_in=0.5,sigma_out=0.9,opening=30",
    "pentapole": "pentapole:sigma_in=0.5,sigma_out=0.9,center=0.25",
    "multipole": "multipole:sigma_in=0.5,sigma_out=0.9,poles=6,opening=25,rotate=15",
    "gaussian": "gaussian:sigma=0.25",
    "elliptical": "elliptical:sigma_in=0.3,sigma_out=0.9,aspect=0.5,rotate=20",
    "pixel": "pixel",
}


def test_every_kind_parses_builds_a_source_and_an_imager():
    assert set(KINDS) == set(SPECS)
    sx, sy = _grid(41)
    for kind, spec in SPECS.items():
        source = parse_spec(spec)
        assert source.kind == kind
        values = source(sx, sy)
        assert values.shape == sx.shape and np.isfinite(values).all() and values.min() >= 0.0
        beyond = np.hypot(sx, sy) > source.sigma_max + 1e-9
        assert not (values[beyond] > 0).any(), f"{kind} leaks outside sigma_max"
        # A deliberately small kernel domain keeps the SVD cheap; this checks the kernel accepts the extended source.
        imager = Imager(193.0, 1.35, source, kernel_nm=480.0, energy=1.0)
        kernels = imager.kernels(16.0, 480.0)
        assert kernels.n >= 1 and kernels.energy_fraction > 0.99
        assert source_text(source)


def test_parse_spec_defaults_and_errors():
    quasar = parse_spec("quasar")
    assert quasar.rotate_deg == 45.0 and quasar.sigma_in == 0.5 and quasar.sigma_out == 0.8
    assert parse_spec("cquad").rotate_deg == 0.0
    assert parse_spec("multipole:poles=6").poles == 6
    assert parse_spec("elliptical").aspect == 0.6
    assert parse_spec("pixel").pixels == default_pixels()

    for bad in ("nope", "annular:sigma_in=0.9,sigma_out=0.5", "annular:sigma_out=2", "dipole:orientation=z",
                "multipole:poles=99", "multipole:poles=x", "quad:opening=30", "gaussian:aspect=0.5",
                "annular:sigma_out", "pixel:poles=4", "elliptical:aspect=0.01"):
        with pytest.raises(ValueError):
            parse_spec(bad)


def test_extended_source_round_trips_through_kernel_equality_and_node_matching():
    node = node_by_key("node_45")
    source = Source.quasar(0.6, 0.9)
    assert source == node.optics.source
    imager = Imager(node.optics.wavelength, node.optics.na, source, n_image=node.optics.n_image)
    assert node_matching(imager) is node
    assert Source.annular(0.6, 0.9) != KernelSource.annular(0.6, 0.8)
    assert Source.pixel() != Source.pixel(tuple([1.0] + [0.0] * (PIXEL_N * PIXEL_N - 1)))


def test_cli_source_override_reaches_the_report(tmp_path):
    from noviceopc.cli import main

    report = tmp_path / "pw.json"
    code = main(["pw", "--case", "isolated_line", "--source", "gaussian:sigma=0.2", "--dose", "1.0",
                 "--defocus", "0", "--no-mef", "--report", str(report), "-q"])
    assert code == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["process"]["source"] == "gaussian sigma 0.2"


def test_cli_rejects_a_bad_source_spec(capsys):
    from noviceopc.cli import main

    assert main(["pw", "--case", "isolated_line", "--source", "quasar:sigma_in=0.9,sigma_out=0.5"]) == 2
    assert "--source" in capsys.readouterr().err
