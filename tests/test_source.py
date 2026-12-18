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
    EXPORT_GRID,
    KINDS,
    PIXEL_N,
    Source,
    as_source,
    default_pixels,
    parse_spec,
    pixel_n_of,
    resample_pixels,
    signature,
    source_text,
)
from noviceopc.process.source_io import read_source_map, write_source_map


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


# ------------------------------------------------------------------------------------------------ source map I/O
def _grayscale_pixels(n: int = 5) -> tuple[float, ...]:
    levels = (0.0, 0.25, 0.5, 0.75, 1.0)
    out: list[float] = []
    for j in range(n):
        cy = -1.0 + (j + 0.5) * 2.0 / n
        for i in range(n):
            cx = -1.0 + (i + 0.5) * 2.0 / n
            out.append(levels[(i + 2 * j) % 5] if cx * cx + cy * cy <= 1.0 else 0.0)
    return tuple(out)


@pytest.mark.parametrize("ext", [".src", ".csv", ".txt", ".json"])
def test_source_map_round_trips_for_every_format(tmp_path, ext):
    source = Source.pixel(_grayscale_pixels(5))
    path = tmp_path / f"shape{ext}"
    n = write_source_map(path, source)
    assert n == 5
    back = read_source_map(path)
    assert back.kind == "pixel" and back.pixel_n == 5
    assert np.allclose(back.pixels, source.pixels, atol=1e-6)
    assert back == source


def test_src_file_is_a_documented_plain_matrix(tmp_path):
    source = Source.pixel(_grayscale_pixels(5))
    path = tmp_path / "shape.src"
    write_source_map(path, source)
    text = path.read_text(encoding="utf-8")
    assert "src-v1" in text and "grid: 5 x 5" in text and "top_first" in text
    data = np.loadtxt(path, comments="#")          # the format is meant to be read by ordinary tools too
    assert data.shape == (5, 5)
    # Row 0 of the file is +sigma_y; our internal pixels store row 0 = lowest sy, so the file is the flipped grid.
    internal = np.asarray(source.pixels).reshape(5, 5)
    assert np.allclose(data, internal[::-1, :], atol=1e-6)


def test_parametric_source_is_exported_as_a_sampled_map(tmp_path):
    source = Source.quasar(0.6, 0.9)
    path = tmp_path / "quasar.src"
    n = write_source_map(path, source)
    assert n == EXPORT_GRID
    assert "quasar" in path.read_text(encoding="utf-8")
    back = read_source_map(path)
    assert back.kind == "pixel" and back.pixel_n == EXPORT_GRID
    assert back(*_point(0.75, 45.0)) == 1.0           # a pole survives the sampling
    assert back(0.0, 0.0) == 0.0                      # so does the dark centre
    assert back(*_point(0.75, 0.0)) == 0.0


def test_reader_accepts_plain_orientations_labeled_csv_and_dimension_headers(tmp_path):
    plain = tmp_path / "plain.txt"
    plain.write_text("Illumination source map\n1 1 1\n0 0 0\n0 0 0\n", encoding="utf-8")
    top_first = read_source_map(plain)
    assert top_first.pixel_n == 3
    assert top_first.pixels[-3:] == (1.0, 1.0, 1.0) and top_first.pixels[:3] == (0.0, 0.0, 0.0)

    y_up = tmp_path / "yup.src"
    y_up.write_text("# orientation: bottom_first\n1 1 1\n0 0 0\n0 0 0\n", encoding="utf-8")
    bottom_first = read_source_map(y_up)
    assert bottom_first.pixels[:3] == (1.0, 1.0, 1.0) and bottom_first.pixels[-3:] == (0.0, 0.0, 0.0)

    sized = tmp_path / "sized.src"
    sized.write_text("3 3\n0 0 0\n0 255 0\n0 0 0\n", encoding="utf-8")
    scaled = read_source_map(sized)
    assert scaled.pixel_n == 3 and scaled.pixels[4] == 1.0 and max(scaled.pixels) == 1.0

    single = tmp_path / "single.src"
    single.write_text("3\n0 1 0\n1 1 1\n0 1 0\n", encoding="utf-8")
    solo = read_source_map(single)
    assert solo.pixel_n == 3 and sum(solo.pixels) == 5.0

    labeled = tmp_path / "labeled.csv"
    labeled.write_text(", -0.6667, 0.0, 0.6667\n"
                       "-0.6667, 0, 0, 0\n"
                       "0.0, 0, 1, 0\n"
                       "0.6667, 0, 0, 0\n", encoding="utf-8")
    table = read_source_map(labeled)
    assert table.pixel_n == 3 and table.pixels[4] == 1.0 and sum(table.pixels) == 1.0

    payload = tmp_path / "flat.json"
    payload.write_text(json.dumps({"grid": [3, 3], "values": [0, 0, 0, 0, 1, 0, 0, 0, 0]}), encoding="utf-8")
    flat = read_source_map(payload)
    assert flat.pixel_n == 3 and flat.pixels[4] == 1.0


def test_source_map_reader_rejects_unusable_files(tmp_path):
    cases = {
        "empty.src": "",
        "zeros.src": "0 0 0\n0 0 0\n0 0 0\n",
        "ragged.src": "1 2 3\n4 5\n6 7 8\n",
        "nonsquare.src": "1 2 3\n4 5 6\n",
        "nan.src": "1 nan 0\n0 0 0\n0 0 0\n",
        "wrong_grid.src": "# grid: 5 x 5\n0 0 0\n0 1 0\n0 0 0\n",
        "tiny.src": "1 0\n0 1\n",
        "bad.csv": "1,2,3\n4,oops,6\n7,8,9\n",
        "bad.json": "{not json",
        "shape.json": json.dumps({"grid": [3, 3], "values": [[1, 2], [3, 4]]}),
    }
    for name, text in cases.items():
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            read_source_map(path)
    with pytest.raises(ValueError):
        read_source_map(tmp_path / "unknown.png")


def test_resample_pixels_keeps_the_pupil_mask_and_area():
    base = default_pixels(11)
    assert resample_pixels(base, 11) == base
    up = resample_pixels(base, 21)
    assert pixel_n_of(up) == 21 and len(up) == 21 * 21
    arr = np.asarray(up)
    assert arr.min() >= 0.0 and arr.max() == pytest.approx(1.0)
    axis = -1.0 + (np.arange(21) + 0.5) * 2.0 / 21
    cx, cy = np.meshgrid(axis, axis)
    assert np.all(arr.reshape(21, 21)[cx * cx + cy * cy > 1.0] == 0.0)
    assert abs(float(arr.mean()) - float(np.asarray(base).mean())) < 0.04
    with pytest.raises(ValueError):
        resample_pixels(base, 1)


def test_pixel_n_tracks_the_grid_shape():
    assert Source.pixel(default_pixels(9)).pixel_n == 9
    assert Source.pixel((1.0, 2.0, 3.0)).pixel_n == 0
    assert Source.conventional(0.5).pixel_n == 0
    assert source_text(Source.pixel(default_pixels(9))).startswith("pixel 9x9")


def test_cli_source_file_override_reaches_the_report(tmp_path):
    from noviceopc.cli import main

    source_path = tmp_path / "disk.src"
    write_source_map(source_path, Source.pixel(default_pixels(5)))
    report = tmp_path / "pw.json"
    code = main(["pw", "--case", "isolated_line", "--source-file", str(source_path), "--dose", "1.0",
                 "--defocus", "0", "--no-mef", "--report", str(report), "-q"])
    assert code == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["process"]["source"].startswith("pixel 5x5")


def test_cli_rejects_both_source_flags(capsys):
    from noviceopc.cli import main

    assert main(["pw", "--case", "isolated_line", "--source", "gaussian:sigma=0.2",
                 "--source-file", "x.src"]) == 2
    assert "mutually exclusive" in capsys.readouterr().err
