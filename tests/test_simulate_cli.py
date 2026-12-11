"""``noviceopc simulate``: the print, without OPC.

These check what the command line owns: the contour ends up on disk, the report describes the same frame, and the
input rules (layer, node) are the ones ``opc`` uses too."""
from __future__ import annotations

import json

import pytest

from noviceopc.cli import main
from noviceopc.kernel.geometry import rectangle
from noviceopc.process.layout_io import read_polygons, write_polygons


def _layout(path, layers=(1,)):
    polys = [rectangle(-45.0 + 200.0 * i, -100.0, -20.0 + 200.0 * i, 100.0, layer=layer)
             for i, layer in enumerate(layers)]
    write_polygons(path, polys)
    return path


def test_simulate_writes_the_print_and_a_report(tmp_path, capsys):
    out, report = tmp_path / "print.gds", tmp_path / "report.json"
    code = main(["simulate", "--case", "isolated_line", "--quality", "standard",
                 "--out-print", str(out), "--report", str(report)])
    assert code == 0
    assert "wrote" in capsys.readouterr().out

    printed = read_polygons(out)
    data = json.loads(report.read_text(encoding="utf-8"))
    assert printed                                   # an isolated line prints as one contour
    # GDSII writers fracture long boundaries, so the file may hold more polygons than there are contours.
    assert data["print"]["polygons"] <= len(printed)
    assert data["process"]["quality"] == "standard"
    assert data["print"]["epe_nm"]["rms"] > 0.0      # as drawn, the line does not print exactly
    area = sum(p.to_shapely().area for p in printed)
    assert area == pytest.approx(data["print"]["area_nm2"], rel=0.02)


def test_simulate_handles_a_dark_field_case(tmp_path):
    """A contact hole is unexposed-on-chrome: the contour is the bright region, not the dark one."""
    out = tmp_path / "contact.gds"
    assert main(["simulate", "--case", "contact", "--quality", "draft", "--out-print", str(out), "-q"]) == 0
    assert read_polygons(out)


def test_simulate_shares_the_layer_rule(tmp_path, capsys):
    path = _layout(tmp_path / "two.gds", layers=(1, 2))
    assert main(["simulate", str(path), "--node", "node_90"]) == 2
    assert "--layer" in capsys.readouterr().err


def test_simulate_quiet_writes_nothing(tmp_path, capsys):
    out = tmp_path / "p.gds"
    assert main(["simulate", "--case", "isolated_line", "--quality", "draft", "--out-print", str(out), "-q"]) == 0
    assert capsys.readouterr().out == ""
    assert out.exists()


def test_simulate_target_checks_a_correction(tmp_path):
    """The closed loop: correct a drawn line, then measure the corrected mask against the drawing."""
    from noviceopc.process import case_by_key

    drawn, fixed, report = tmp_path / "drawn.gds", tmp_path / "fixed.gds", tmp_path / "r.json"
    write_polygons(drawn, case_by_key("isolated_line").target())
    assert main(["opc", str(drawn), "--node", "node_45", "--max-iter", "3", "--out", str(fixed), "-q"]) == 0
    assert main(["simulate", str(fixed), "--node", "node_45", "--target", str(drawn), "--quality", "draft",
                 "--out-print", str(tmp_path / "print.gds"), "--report", str(report), "-q"]) == 0

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["measurement"]["against"] == str(drawn)
    assert data["measurement"]["fragments"] == 22
    assert data["print"]["epe_nm"]["rms"] < 4.0        # the correction lands far closer than the 5+ nm it started at


def test_simulate_target_layer_resolves_a_multi_layer_target(tmp_path, capsys):
    """A case has no layers of its own, so a multi-layer --target used to ask for --layer -- which --case forbids."""
    from noviceopc.process import case_by_key

    target = tmp_path / "target.gds"
    drawing = list(case_by_key("isolated_line").target())
    write_polygons(target, drawing + [rectangle(300.0, -50.0, 400.0, 50.0, layer=2)])
    args = ["simulate", "--case", "isolated_line", "--target", str(target), "--quality", "draft",
            "--out-print", str(tmp_path / "p.gds")]

    assert main(args) == 2
    assert "--target-layer" in capsys.readouterr().err

    assert main([*args, "--target-layer", "1", "-q"]) == 0
