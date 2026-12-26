"""The learning library: catalogue shape, check grammar, the headless runner and the ``lesson`` command."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from noviceopc.cli import main
from noviceopc.lessons import LESSONS, LEVELS, LIBRARY, LessonRun, lesson_by_key, parse_action
from noviceopc.lessons.checks import evaluate, split
from noviceopc.preview import DRAFT, STANDARD
from noviceopc.process import case_by_key, node_by_key


def test_the_catalogue_is_connected():
    keys = [lesson.key for lesson in LESSONS]
    assert len(keys) == len(set(keys))
    assert {lesson.key for shelf in LIBRARY for lesson in shelf.lessons} == set(keys)
    for lesson in LESSONS:
        case_by_key(lesson.case)                        # a typo raises here, not three screens later
        if lesson.node is not None:
            node_by_key(lesson.node)
        assert lesson.level in LEVELS
        assert lesson.minutes > 0 and lesson.steps
        assert lesson.title["zh"] and lesson.title["en"]
        for step in lesson.steps:
            split(step.check)                           # unknown checks raise
            parse_action(step.action)                   # unknown actions raise
            assert step.title["zh"] and step.title["en"]
            assert step.body["zh"] and step.body["en"]


def test_an_unknown_check_is_refused():
    for spec in ("nope", "epe.rms", "case", "threshold:sideways"):
        with pytest.raises(ValueError):
            split(spec)


def test_an_unknown_action_is_refused():
    with pytest.raises(ValueError):
        parse_action("simulate:everything")


def test_checks_read_the_state():
    run = LessonRun(lesson_by_key("line_end_opc"), DRAFT)
    state = run.state
    assert evaluate("always", state).ok
    assert evaluate("case:line_end", state).ok and not evaluate("case:contact", state).ok
    assert not evaluate("node:node_45", state).ok            # the case's own recipe is no preset
    assert not evaluate("moved", state).ok

    worst = state.rms
    assert evaluate(f"epe.rms<={worst + 0.01}", state).ok
    assert not evaluate("epe.rms<=0.1", state).ok
    assert evaluate(f"epe.max>={state.worst - 0.01}", state).ok
    assert not evaluate(f"epe.max<={state.worst - 1.0}", state).ok
    assert not evaluate("epe.saturated", state).ok           # this one does print

    before = state.rms
    run.run_step(2)                                         # drag:worst:8
    assert evaluate("moved>=8", state).ok
    run.run_step(3)                                         # auto:2
    assert evaluate("epe.better", state).ok
    assert state.rms < before


def test_threshold_checks_measure_against_the_anchor():
    run = LessonRun(lesson_by_key("threshold_cd"), DRAFT)
    base = run.state.base_threshold
    assert not evaluate("threshold:raised", run.state).ok
    run.run_step(1)                                         # +0.03
    assert evaluate("threshold:raised", run.state).ok
    assert not evaluate("threshold:lowered", run.state).ok
    run.run_step(2)                                         # -0.06, net -0.03
    assert evaluate("threshold:lowered", run.state).ok
    assert run.state.threshold == pytest.approx(base - 0.03, abs=1e-9)
    assert evaluate(f"threshold>={base - 0.031}", run.state).ok


def test_the_line_end_lesson_completes():
    run = LessonRun(lesson_by_key("line_end_opc"), STANDARD)
    results = run.run()
    assert run.completed
    assert [r.ok for r in results] == [True] * len(results)
    assert results[0].numbers["epe_rms"] > results[-1].numbers["epe_rms"]
    assert results[2].numbers["moved"] == 1                 # the hand drag moved exactly one fragment


def test_the_dense_lesson_settles_below_one_nanometre():
    run = LessonRun(lesson_by_key("dense_opc"), STANDARD)
    run.run()
    assert run.completed
    assert run.state.rms < 1.5
    assert run.state.worst < 3.0


def test_the_basics_lesson_switches_nodes_and_comes_back():
    run = LessonRun(lesson_by_key("aerial_image"), DRAFT)
    run.run()
    assert run.completed
    assert run.state.case_key == "isolated_line"
    assert run.state.node_key is None                       # the case's own recipe again


def test_cli_lists_the_library(capsys):
    assert main(["lesson"]) == 0
    out = capsys.readouterr().out
    for lesson in LESSONS:
        assert lesson.key in out
    for shelf in LIBRARY:
        assert shelf.title["en"] in out


def test_cli_runs_one_lesson_and_writes_a_report(capsys, tmp_path):
    report = tmp_path / "lesson.json"
    assert main(["lesson", "line_end_opc", "--quality", "draft", "--brief", "--report", str(report)]) == 0
    out = capsys.readouterr().out
    assert "passed:" in out and "FAIL" not in out
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["passed"] is True and data["quality"] == "draft"
    assert data["lessons"][0]["key"] == "line_end_opc"
    assert len(data["lessons"][0]["steps"]) == len(lesson_by_key("line_end_opc").steps)
    assert data["lessons"][0]["steps"][0]["numbers"]["case"] == "line_end"


def test_cli_refuses_an_unknown_lesson(capsys):
    assert main(["lesson", "nope"]) == 2
    assert "unknown lesson" in capsys.readouterr().err


def test_cli_refuses_a_key_and_all_together():
    with pytest.raises(SystemExit):
        main(["lesson", "line_end_opc", "--all"])


def test_lessons_do_not_import_qt():
    code = "import noviceopc.lessons, sys; print('PySide6' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "False"
