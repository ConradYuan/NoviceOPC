"""``noviceopc opc``: the command line around the OPC engine.

The engine has its own tests; these cover what the command line owns -- which layers get corrected, what ends up on
disk, the report, and the refusals that keep a wrong invocation from silently correcting the wrong geometry."""
from __future__ import annotations

import json

import pytest

from noviceopc.cli import main
from noviceopc.kernel.geometry import rectangle
from noviceopc.process.layout_io import layers_of, read_polygons, write_polygons


def _layout(path, layers=(1,)):
    """A tiny layout with one 90 nm line per layer, written to `path` (wide enough to print at node_90)."""
    polys = [rectangle(-45.0 + 200.0 * i, -100.0, 45.0 + 200.0 * i, 100.0, layer=layer)
             for i, layer in enumerate(layers)]
    write_polygons(path, polys)
    return path


def test_opc_case_writes_a_mask_and_a_report(tmp_path, capsys):
    out, report = tmp_path / "mask.gds", tmp_path / "report.json"
    code = main(["opc", "--case", "isolated_line", "--max-iter", "2", "--out", str(out),
                 "--report", str(report), "-v"])
    assert code == 0
    captured = capsys.readouterr()
    assert "wrote" in captured.out
    assert "rms" in captured.err                      # -v echoes every iteration

    assert read_polygons(out)                         # the mask is a readable layout file
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["input"]["case"] == "isolated_line"
    assert data["input"]["polygons"] == 1
    assert data["opc"]["stage"] == "model"
    assert data["opc"]["epe_after_nm"]["rms"] <= data["opc"]["epe_before_nm"]["rms"]
    assert data["opc"]["prints"] is True and data["opc"]["epe_saturated"] is False
    from noviceopc.process import default_opc_config

    expected = default_opc_config()
    expected["model"]["max_iter"] = 2                          # --max-iter is what the run actually used
    assert data["opc"]["options"] == expected
    assert data["input"]["config"] is None
    from noviceopc.process import case_by_key, layout_extent

    case = case_by_key("isolated_line")
    expected_margin = case.recipe.margin_for(layout_extent(case.target()))
    assert data["process"]["margin_nm"] == pytest.approx(expected_margin)
    assert data["process"]["margin_nm"] > case.recipe.margin          # not the fixed 480 nm
    assert data["output"] == str(out)


def test_opc_needs_a_node_for_a_file(tmp_path, capsys):
    path = _layout(tmp_path / "one.gds")
    assert main(["opc", str(path)]) == 2
    assert "--node" in capsys.readouterr().err


def test_opc_refuses_to_guess_which_layer_to_correct(tmp_path, capsys):
    path = _layout(tmp_path / "two.gds", layers=(1, 2))
    assert main(["opc", str(path), "--node", "node_90"]) == 2
    err = capsys.readouterr().err
    assert "--layer" in err and "1:0" in err and "2:0" in err


def test_opc_rejects_an_unknown_layer(tmp_path, capsys):
    path = _layout(tmp_path / "two.gds", layers=(1, 2))
    assert main(["opc", str(path), "--node", "node_90", "--layer", "9"]) == 2
    assert "no layer 9:0" in capsys.readouterr().err


def test_opc_corrects_only_the_named_layer(tmp_path, capsys):
    path = _layout(tmp_path / "two.gds", layers=(1, 2))
    out = tmp_path / "fixed.gds"
    code = main(["opc", str(path), "--node", "node_90", "--layer", "2", "--stage", "rule",
                 "--bias", "100:6", "--out", str(out), "--quiet"])
    assert code == 0
    assert capsys.readouterr().out == ""              # --quiet keeps stdout clean for pipelines
    assert {p.key for p in read_polygons(out)} == {(2, 0)}


def test_opc_rejects_a_file_and_a_case_together(tmp_path, capsys):
    path = _layout(tmp_path / "one.gds")
    assert main(["opc", str(path), "--case", "isolated_line", "--node", "node_90"]) == 2
    assert "not both" in capsys.readouterr().err


def test_opc_help_documents_the_stages(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["opc", "--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "model" in out and "inverse" in out and "--layer" in out


def test_max_iter_must_be_a_positive_count(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["opc", "--case", "isolated_line", "--max-iter", "0"])
    assert exc.value.code == 2
    assert "positive integer" in capsys.readouterr().err


def test_sraf_bars_can_be_moved_to_their_own_layer_and_are_reported_one_by_one(tmp_path):
    out, report = tmp_path / "mask.gds", tmp_path / "report.json"
    code = main(["opc", "--case", "isolated_line", "--stage", "rule", "--sraf", "--sraf-layer", "5:2",
                 "--sraf-width", "36", "--sraf-max-bars", "2", "--out", str(out), "--report", str(report), "-q"])
    assert code == 0

    layers = layers_of(read_polygons(out))
    assert set(layers) == {(1, 0), (5, 2)}                  # the bars are separable after writing, at last

    data = json.loads(report.read_text(encoding="utf-8"))
    sraf = data["opc"]["sraf"]
    assert sraf["enabled"] is True
    assert sraf["placed"] == len(layers[(5, 2)]) > 0
    assert sraf["placed"] == data["opc"]["assists"]
    assert sraf["settings"]["width_nm"] == 36.0 and sraf["settings"]["max_bars"] == 2
    assert sraf["settings"]["distance_nm"] == 150.0          # the kernel default is stated, not implied
    for bar in sraf["bars"]:
        assert (bar["layer"], bar["datatype"]) == (5, 2)
        assert 0.0 < bar["width_nm"] <= 36.0                 # the printability check only ever narrows
        assert bar["length_nm"] > bar["width_nm"]
        x0, y0, x1, y1 = bar["bbox"]
        assert bar["width_nm"] == min(x1 - x0, y1 - y0)


def test_sraf_options_without_sraf_do_nothing_and_say_so(tmp_path, capsys):
    out = tmp_path / "mask.gds"
    code = main(["opc", "--case", "isolated_line", "--stage", "rule", "--sraf-width", "36", "--out", str(out), "-q"])
    assert code == 0
    assert "only matter with --sraf" in capsys.readouterr().err
    assert set(layers_of(read_polygons(out))) == {(1, 0)}    # no bars, and nothing moved to another layer


def test_the_report_states_the_sraf_settings_it_actually_used(tmp_path):
    """Without --sraf the section still exists: a reader should not have to infer "no assists" from a missing key."""
    out, report = tmp_path / "mask.gds", tmp_path / "report.json"
    assert main(["opc", "--case", "isolated_line", "--stage", "rule", "--out", str(out),
                 "--report", str(report), "-q"]) == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    sraf = data["opc"]["sraf"]
    assert sraf["enabled"] is False and sraf["placed"] == 0 and sraf["bars"] == []
    assert sraf["settings"]["width_nm"] == 40.0             # still says which defaults would have been used


def test_the_opc_model_takes_its_margin_from_the_layout():
    """`node_500 + isolated_line` used a fixed 480 nm margin (22x41 field) while simulate used ~4483 nm; the OPC model
    has to be the same layout-aware model the rest of the tool builds."""
    from noviceopc.cli.common import Layout
    from noviceopc.cli.opc import _model
    from noviceopc.process import case_by_key, layout_extent, node_by_key

    case, node = case_by_key("isolated_line"), node_by_key("node_500")
    target = case.target()
    recipe = node.recipe_for(case.recipe.tone, case.recipe.anchor_shape)
    layout = Layout(target, recipe, [], f"case {case.key}", case.key, node.key, ())
    model = _model(layout)
    assert model.margin == pytest.approx(recipe.margin_for(layout_extent(target)))
    assert model.margin > recipe.margin                       # not the fixed 480 nm of the node preset
    grid = model.grid_for(target)
    assert grid.nx * recipe.pixel >= recipe.optics.kernel_nm
    assert grid.ny * recipe.pixel >= recipe.optics.kernel_nm


def test_opc_reports_that_nothing_prints_and_exits_nonzero(tmp_path, capsys):
    """node_500 cannot print a 90 nm line: the corrected mask has no resist contour, EPE saturates, and the run must
    not report success; the mask is still written for inspection and the report says prints: false."""
    out, report = tmp_path / "mask.gds", tmp_path / "report.json"
    code = main(["opc", "--case", "isolated_line", "--node", "node_500", "--stage", "rule",
                 "--bias", "100:0", "--out", str(out), "--report", str(report), "-q"])
    captured = capsys.readouterr()
    assert code == 3
    assert captured.out == ""                                 # -q keeps stdout clean; the verdict is on stderr
    assert "nothing prints" in captured.err
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["opc"]["prints"] is False
    assert data["opc"]["epe_saturated"] is True
    assert data["opc"]["epe_after_nm"]["rms"] == pytest.approx(data["opc"]["epe_after_nm"]["max"])   # saturated
    assert out.exists()                                       # still written, for inspection


def test_opc_inverse_stage_runs_the_ilt_driver_with_its_preset(tmp_path, capsys):
    cfg = tmp_path / "ilt.json"
    cfg.write_text(json.dumps({"stages": ["inverse"], "inverse": {"pixel": 24.0, "iterations": 2}}),
                   encoding="utf-8")
    out, report = tmp_path / "ilt_mask.gds", tmp_path / "ilt_report.json"
    code = main(["opc", "--case", "isolated_line", "--config", str(cfg), "--out", str(out),
                 "--report", str(report), "-q"])
    assert code == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["opc"]["stage"] == "inverse"
    assert data["opc"]["iterations"] == 3
    assert data["opc"]["log"][-1]["stop"] in ("tol", "max_iter")
    assert data["opc"]["options"]["inverse"] == {
        "pixel": 24.0, "iterations": 2, "step": 0.25, "steepness": 40.0, "gamma_binary": 0.02, "tv": 0.0,
        "min_feature": 12.0, "manhattan": False, "simplify": 2.0, "init": "target", "tol": 2.0,
    }
    assert read_polygons(out)
