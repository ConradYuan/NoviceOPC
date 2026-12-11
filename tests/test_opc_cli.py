"""``noviceopc opc``: the command line around the OPC engine.

The engine has its own tests; these cover what the command line owns -- which layers get corrected, what ends up on
disk, the report, and the refusals that keep a wrong invocation from silently correcting the wrong geometry."""
from __future__ import annotations

import json

import pytest

from noviceopc.cli import main
from noviceopc.kernel.geometry import rectangle
from noviceopc.process.layout_io import read_polygons, write_polygons


def _layout(path, layers=(1,)):
    """A tiny layout with one line per layer, written to `path`."""
    polys = [rectangle(-45.0 + 200.0 * i, -100.0, -20.0 + 200.0 * i, 100.0, layer=layer)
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
