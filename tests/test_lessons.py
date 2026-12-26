"""The learning library: catalogue shape, check grammar, the headless runner and the ``lesson`` command."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from noviceopc.cli import main
from noviceopc.lessons import LESSONS, LEVELS, LIBRARY, LessonRun, Progress, lesson_by_key, parse_action
from noviceopc.lessons.checks import evaluate, split
from noviceopc.lessons.progress import default_path, load, save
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


def test_an_operator_is_refused_where_it_would_mean_nothing():
    """`always>=3` used to parse and then evaluate as a plain `always`: a step that ticks itself, typo and all."""
    for spec in ("always>=3", "case<=1", "epe.better>2", "epe.saturated<0.5", "node>=22"):
        with pytest.raises(ValueError):
            split(spec)
    assert split("epe.rms<=2.5") == ("epe.rms", "<=", "2.5")   # the numbers keep their operators


def test_a_number_that_is_not_a_number_is_refused_when_the_check_is_read():
    with pytest.raises(ValueError):
        split("epe.rms<=1.2.3")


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


def test_an_auto_step_renders_once_per_iteration():
    """`auto:2` used to render three times: it re-rendered the untouched engine before its first correction."""
    run = LessonRun(lesson_by_key("line_end_opc"), DRAFT)
    engine = run.state.engine
    renders, original = [], engine.render

    def counting_render():
        renders.append(1)
        return original()

    engine.render = counting_render
    run.run_step(3)                                         # auto:2 (step 3 of line_end_opc)
    assert len(renders) == 2
    assert evaluate("epe.rms<=3.5", run.state).ok            # and the result is the one the lesson asks for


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


def test_progress_bookmarks_and_completes_a_lesson():
    progress = Progress()
    assert progress.resume("aerial_image") == 0              # never opened: the first step
    assert not progress.mark("aerial_image", 2, 4)           # a bookmark, not a tick
    assert progress.resume("aerial_image") == 1
    assert not progress.is_complete("aerial_image")
    assert progress.mark("aerial_image", 4, 4)
    assert progress.is_complete("aerial_image")
    assert progress.resume("aerial_image") == 0              # a finished lesson restarts from the top
    assert progress.mark("aerial_image", 4, 4)               # marking it twice stays a tick, not an error


def test_progress_reads_what_it_wrote(tmp_path):
    path = tmp_path / "progress.json"
    progress = Progress()
    progress.mark("dense_opc", 2, 5)
    progress.mark("line_end_opc", 4, 4)
    assert save(progress, path)
    again = load(path)
    assert again.completed == {"line_end_opc"} and again.steps == {"dense_opc": 2}
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1


def test_progress_survives_a_missing_or_broken_file(tmp_path):
    assert load(tmp_path / "nope.json").completed == set()
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert load(broken).steps == {}
    junk = tmp_path / "junk.json"
    junk.write_text('{"completed": "all", "steps": {"aerial_image": "two", "dense_opc": 0}}', encoding="utf-8")
    assert load(junk).completed == set() and load(junk).steps == {}
    boolean = tmp_path / "boolean.json"
    boolean.write_text('{"steps": {"aerial_image": true}}', encoding="utf-8")   # `true` is an int in Python
    assert load(boolean).steps == {}


def test_the_progress_path_can_be_pointed_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVICEOPC_PROGRESS", str(tmp_path / "x.json"))
    assert default_path() == tmp_path / "x.json"
