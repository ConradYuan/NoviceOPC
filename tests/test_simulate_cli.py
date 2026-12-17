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
    from noviceopc.process import case_by_key, layout_extent

    case = case_by_key("isolated_line")
    expected_margin = case.recipe.margin_for(layout_extent(case.target()))
    assert data["process"]["margin_nm"] == pytest.approx(expected_margin)   # the engine's margin, not the fixed 480
    assert data["process"]["grid"][0] * data["process"]["pixel_nm"] >= case.recipe.optics.kernel_nm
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


def _two_layer(path):
    """One 90 nm line on 1:0 and one 40 nm bar 100 nm away on 5:2 (a hand-made SRAF layout)."""
    write_polygons(path, [rectangle(-45.0, -300.0, 45.0, 300.0, layer=1, datatype=0),
                          rectangle(-185.0, -250.0, -145.0, 250.0, layer=5, datatype=2)])
    return path


def test_assist_layers_are_in_the_mask_and_not_the_target(tmp_path):
    path = _two_layer(tmp_path / "layout.gds")
    bare, withbars = tmp_path / "bare.gds", tmp_path / "withbars.gds"
    report = tmp_path / "report.json"

    assert main(["simulate", str(path), "--node", "node_90", "--layer", "1:0", "--quality", "draft",
                 "--out-print", str(bare)]) == 0
    assert main(["simulate", str(path), "--node", "node_90", "--layer", "1:0", "--assist-layer", "5:2",
                 "--quality", "draft", "--out-print", str(withbars), "--report", str(report)]) == 0

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["input"]["polygons"] == 1                     # the bar is not target geometry
    assert data["input"]["assists"] == 1
    assert data["input"]["assist_layers"] == ["layer 5:2"]

    def summed_width(p):
        """Total x-extent of the printed contours: one number to compare two prints by."""
        return sum(q.bbox[2] - q.bbox[0] for q in read_polygons(p))

    # The assist bar changes what prints -- by how much is optics, so the test pins that it is not a rounding blip.
    assert abs(summed_width(withbars) - summed_width(bare)) > 1.0


def test_a_layer_cannot_be_target_and_assist_at_once(tmp_path, capsys):
    path = _two_layer(tmp_path / "layout.gds")
    code = main(["simulate", str(path), "--node", "node_90", "--layer", "5:2", "--assist-layer", "5:2"])
    assert code == 2
    assert "cannot be both" in capsys.readouterr().err


def test_assist_layers_choose_the_target_when_only_one_is_left(tmp_path):
    """`--assist-layer` is not a guess: it removes the bars first, and one remaining layer is then unambiguous."""
    path = _two_layer(tmp_path / "layout.gds")
    out, report = tmp_path / "print.gds", tmp_path / "report.json"
    assert main(["simulate", str(path), "--node", "node_90", "--assist-layer", "5:2", "--quality", "draft",
                 "--out-print", str(out), "--report", str(report)]) == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["input"]["layers"] == ["layer 1:0"] and data["input"]["assists"] == 1


def test_a_teaching_case_has_no_assist_layers(tmp_path, capsys):
    code = main(["simulate", "--case", "isolated_line", "--assist-layer", "5:2"])
    assert code == 2
    assert "teaching case" in capsys.readouterr().err
