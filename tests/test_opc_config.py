"""``--config``: the full OPC option set as JSON, and how the CLI merges it with explicit flags."""
from __future__ import annotations

import json

import pytest

from noviceopc.cli import main
from noviceopc.kernel.opc.common import (
    FragmentOptions,
    ModelOptions,
    MRCOptions,
    RuleOptions,
    SRAFOptions,
)
from noviceopc.process import ILT_DEFAULTS, IltOptions, default_opc_options
from noviceopc.process.layout_io import layers_of, read_polygons
from noviceopc.process.opc_config import (
    CONFIG_VERSION,
    default_opc_config,
    default_opc_config_text,
    opc_options_to_dict,
    parse_opc_config,
    read_opc_config,
    write_opc_config,
)

FULL = {
    "version": 1,
    "stages": ["sraf", "rule"],
    "fragments": {"max_len": 110.0, "min_len": 30.0, "corner_len": 25.0, "lineend_max": 200.0},
    "mrc": {"grid": 2.0, "max_bias": 60.0, "max_step": 10.0, "min_step": 0.25, "max_jog": 30.0,
            "min_width": 20.0, "min_space": 40.0},
    "rule": {"bias_table": [[100.0, 4.0], [500.0, 0.0]], "serif": 12.0, "notch": 8.0, "hammer_ext": 10.0,
             "hammer_wing": 15.0, "hammer_len": 20.0, "contact_bias": 5.0, "contact_max": 200.0,
             "max_space": 1500.0},
    "model": {"max_iter": 3, "gain": 0.5, "tol": 0.5, "search": 120.0, "init_from_rule": False},
    "inverse": {"pixel": 4.0, "iterations": 10, "step": 0.3, "steepness": 30.0, "gamma_binary": 0.05,
                "tv": 0.01, "min_feature": 20.0, "manhattan": True, "simplify": 2.0, "init": "blurred",
                "tol": 0.8},
    "sraf": {"width": 30.0, "distance": 100.0, "pitch": 120.0, "max_bars": 3, "min_space": 300.0,
             "clearance": 80.0, "inset": 20.0, "min_edge": 100.0, "min_width": 20.0, "check_print": False,
             "layer_datatype": 7},
}


def test_default_template_round_trips_to_the_default_options(tmp_path):
    data = json.loads(default_opc_config_text())
    assert data == default_opc_config()
    assert data["version"] == CONFIG_VERSION and data["stages"] == ["model"]

    path = tmp_path / "opc.json"
    path.write_text(default_opc_config_text(), encoding="utf-8")
    assert read_opc_config(path) == default_opc_options()
    assert opc_options_to_dict(default_opc_options()) == data
    assert data["inverse"] == {"pixel": 12.0, "iterations": 20, "step": 0.25, "steepness": 40.0,
                               "gamma_binary": 0.02, "tv": 0.0, "min_feature": 12.0, "manhattan": False,
                               "simplify": 2.0, "init": "target", "tol": 1.5}
    with pytest.raises(ValueError, match="cannot read"):
        read_opc_config(tmp_path / "missing.json")


def test_every_section_and_field_is_read_and_written(tmp_path):
    options = parse_opc_config(FULL)
    assert options.stages == ("sraf", "rule")
    assert options.fragments == FragmentOptions(max_len=110.0, min_len=30.0, corner_len=25.0, lineend_max=200.0)
    assert options.mrc == MRCOptions(grid=2.0, max_bias=60.0, max_step=10.0, min_step=0.25, max_jog=30.0,
                                     min_width=20.0, min_space=40.0)
    assert options.rule == RuleOptions(bias_table=[(100.0, 4.0), (500.0, 0.0)], serif=12.0, notch=8.0,
                                       hammer_ext=10.0, hammer_wing=15.0, hammer_len=20.0, contact_bias=5.0,
                                       contact_max=200.0, max_space=1500.0)
    assert options.model == ModelOptions(max_iter=3, gain=0.5, tol=0.5, search=120.0, init_from_rule=False)
    assert options.inverse == IltOptions(pixel=4.0, iterations=10, step=0.3, steepness=30.0, gamma_binary=0.05,
                                         tv=0.01, min_feature=20.0, manhattan=True, simplify=2.0, init="blurred",
                                         tol=0.8)
    assert options.sraf == SRAFOptions(width=30.0, distance=100.0, pitch=120.0, max_bars=3, min_space=300.0,
                                       clearance=80.0, inset=20.0, min_edge=100.0, min_width=20.0,
                                       check_print=False, layer_datatype=7)

    path = tmp_path / "full.json"
    write_opc_config(path, options)
    assert read_opc_config(path) == options
    assert json.loads(path.read_text(encoding="utf-8")) == FULL


def test_a_partial_config_keeps_the_defaults_for_everything_else():
    options = parse_opc_config({"model": {"max_iter": 3}, "rule": {"serif": 12.0}})
    assert options.stages == ("model",)
    assert options.model == ModelOptions(max_iter=3)
    assert options.rule.serif == 12.0 and options.rule.bias_table == RuleOptions().bias_table
    assert options.fragments == FragmentOptions()
    assert options.mrc == MRCOptions()
    assert options.inverse == ILT_DEFAULTS               # absent inverse fields keep the ILT preset
    assert options.sraf == SRAFOptions()


@pytest.mark.parametrize(("raw", "message"), [
    (["model"], "expected a JSON object"),
    ({"stages": ["model"], "fragements": {}}, "unknown top-level key(s) fragements; accepted: version, stages"),
    ({"model": {"gains": 0.5}}, "model: unknown field(s) gains; accepted: max_iter"),
    ({"model": {"gain": "fast"}}, "model.gain: expected a number"),
    ({"mrc": {"grid": True}}, "mrc.grid: expected a number"),
    ({"model": {"max_iter": 0}}, "model.max_iter: must be at least 1"),
    ({"sraf": {"width": 0}}, "sraf.width: must be greater than 0"),
    ({"stages": "model"}, "stages: expected a list"),
    ({"stages": ["rule", "model"]}, "stages: needs exactly one of rule, model, inverse"),
    ({"stages": ["magic"]}, "stages: unknown stage 'magic'"),
    ({"stages": ["model", "model"]}, "stages: 'model' appears more than once"),
    ({"model": {"init_from_rule": True}}, "model.init_from_rule: not implemented"),
    ({"rule": {"bias_table": 5}}, "rule.bias_table: expected a list"),
    ({"rule": {"bias_table": []}}, "rule.bias_table: needs at least one"),
    ({"rule": {"bias_table": [[100.0]]}}, "rule.bias_table[0]: expected [space_nm, bias_nm]"),
    ({"rule": {"bias_table": [[500.0, 0.0], [100.0, 4.0]]}}, "spaces must increase strictly"),
    ({"inverse": {"init": "random"}}, "inverse.init: expected one of target, blurred"),
    ({"inverse": {"tol": -1.0}}, "inverse.tol: must be at least 0"),
    ({"fragments": {"max_len": 20.0, "min_len": 40.0}}, "fragments.max_len (20) must be at least fragments.min_len"),
    ({"sraf": {"layer_datatype": -1}}, "sraf.layer_datatype: must be at least 0"),
    ({"version": 2}, "version: unsupported version 2"),
    ({"version": True}, "version: unsupported version True"),
])
def test_bad_configs_are_refused_with_the_offending_key(raw, message):
    with pytest.raises(ValueError) as exc:
        parse_opc_config(raw)
    assert message in str(exc.value)


def test_print_defaults_needs_no_layout_and_matches_the_template(capsys):
    assert main(["opc", "--print-defaults"]) == 0
    assert json.loads(capsys.readouterr().out) == default_opc_config()


def test_config_drives_the_run_and_the_report_echoes_every_option(tmp_path):
    config = {
        "stages": ["sraf", "rule"],
        "fragments": {"max_len": 100.0, "min_len": 30.0, "corner_len": 25.0, "lineend_max": 200.0},
        "mrc": {"grid": 2.0, "min_width": 30.0, "min_space": 40.0},
        "rule": {"bias_table": [[100.0, 4.0], [1000.0, 0.5]]},
        "model": {"max_iter": 4},
        "inverse": {"iterations": 7, "init": "blurred"},
        "sraf": {"width": 36.0, "distance": 120.0, "pitch": 120.0, "max_bars": 1, "min_space": 300.0,
                 "clearance": 80.0, "inset": 20.0, "min_edge": 100.0, "min_width": 20.0, "check_print": False,
                 "layer_datatype": 7},
    }
    cfg, out, report = tmp_path / "opc.json", tmp_path / "mask.gds", tmp_path / "report.json"
    cfg.write_text(json.dumps(config), encoding="utf-8")

    code = main(["opc", "--case", "isolated_line", "--config", str(cfg), "--out", str(out),
                 "--report", str(report), "-q"])
    assert code == 0

    data = json.loads(report.read_text(encoding="utf-8"))
    options = data["opc"]["options"]
    assert options == opc_options_to_dict(read_opc_config(cfg))
    assert options["stages"] == ["sraf", "rule"]
    assert options["rule"]["bias_table"] == [[100.0, 4.0], [1000.0, 0.5]]
    assert options["sraf"]["pitch"] == 120.0 and options["sraf"]["layer_datatype"] == 7
    assert data["input"]["config"] == str(cfg)

    sraf = data["opc"]["sraf"]
    assert sraf["enabled"] is True and sraf["placed"] > 0      # 'sraf' in the config stages, no --sraf flag
    assert sraf["settings"]["pitch_nm"] == 120.0 and sraf["settings"]["clearance_nm"] == 80.0
    assert sraf["settings"]["layer_datatype"] == 7
    assert set(layers_of(read_polygons(out))) == {(1, 0), (1, 7)}


def test_explicit_flags_override_the_config_file(tmp_path, capsys):
    config = {
        "stages": ["rule"],
        "rule": {"bias_table": [[100.0, 0.0], [1000.0, 0.0]], "serif": 15.0},
        "model": {"max_iter": 5, "gain": 0.4},
        "mrc": {"max_bias": 50.0},
        "sraf": {"width": 30.0},
    }
    cfg, out, report = tmp_path / "opc.json", tmp_path / "mask.gds", tmp_path / "report.json"
    cfg.write_text(json.dumps(config), encoding="utf-8")
    code = main(["opc", "--case", "isolated_line", "--config", str(cfg), "--stage", "model", "--max-iter", "1",
                 "--sraf-width", "33", "--out", str(out), "--report", str(report), "-q"])
    assert code == 0
    assert "only matter with --sraf" in capsys.readouterr().err

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["opc"]["stage"] == "model"                     # --stage beats the config's stage
    options = data["opc"]["options"]
    assert options["stages"] == ["model"]
    assert options["model"] == {"max_iter": 1, "gain": 0.4, "tol": 1.0, "search": 150.0, "init_from_rule": False}
    assert options["mrc"]["max_bias"] == 50.0                  # untouched config values survive
    assert options["rule"]["serif"] == 15.0
    assert options["sraf"]["width"] == 30.0                    # --sraf-width ignored without an sraf stage
    assert data["opc"]["sraf"]["enabled"] is False


def test_bad_config_file_is_refused_with_exit_two(tmp_path, capsys):
    cfg = tmp_path / "bad.json"
    out = tmp_path / "mask.gds"
    cfg.write_text('{"model": {"max_iter": 0}}', encoding="utf-8")
    assert main(["opc", "--case", "isolated_line", "--config", str(cfg), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "--config" in err and "model.max_iter: must be at least 1" in err
    assert not out.exists()

    cfg.write_text("{not json", encoding="utf-8")
    assert main(["opc", "--case", "isolated_line", "--config", str(cfg), "--out", str(out)]) == 2
    assert "invalid JSON" in capsys.readouterr().err
    assert not out.exists()
