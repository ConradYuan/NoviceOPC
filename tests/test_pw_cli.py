"""``noviceopc pw``: the command line around the process-window scan."""
from __future__ import annotations

import json

from noviceopc.cli import main


def test_pw_prints_a_bossung_table_and_a_report(tmp_path, capsys):
    report = tmp_path / "pw.json"
    code = main(["pw", "--case", "dense_lines", "--dose", "0.96,1.0,1.04", "--defocus=-25,0,25",
                 "--report", str(report)])
    assert code == 0
    out = capsys.readouterr().out
    assert "MEEF" in out and "window" in out
    assert "printed CD" in out

    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["probe"] == {"x_nm": 0.0, "y_nm": 0.0}
    assert data["cd"]["drawn_nm"] == 90.0
    assert data["cd"]["nominal_nm"] > data["cd"]["drawn_nm"]      # dense lines print wide
    assert data["mef"]["value"] > 1.0
    assert len(data["points"]) == 9
    assert data["window"]["dof_nm"] is not None
    assert {row["defocus_nm"] for row in data["window"]["rows"]} == {-25.0, 0.0, 25.0}
    assert data["window"]["blocks"] and data["window"]["blocks"][0]["dof_nm"] >= 0.0


def test_pw_reports_a_probe_that_misses_the_feature(capsys):
    assert main(["pw", "--case", "line_end"]) == 2
    assert "--probe" in capsys.readouterr().err


def test_pw_quiet_writes_nothing(tmp_path, capsys):
    report = tmp_path / "pw.json"
    code = main(["pw", "--case", "isolated_line", "--dose", "0.96,1.04", "--defocus=-25,0,25",
                 "--no-mef", "--report", str(report), "-q"])
    assert code == 0
    assert capsys.readouterr().out == ""
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["mef"]["value"] is None                            # --no-mef skips the two extra renders
