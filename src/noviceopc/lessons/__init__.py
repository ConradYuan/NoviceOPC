"""The learning library: lessons as data, a headless runner, and the checks that say a step is done.

No Qt here and no numerics at import time, so ``noviceopc lesson``, the future home screen and the tests all read the
same catalogue. The dependency direction is the project's usual one: `lessons` sits beside `cli` and `gui`, above
`process` and `preview`, and nothing in it imports either of those front ends::

    from noviceopc.lessons import LIBRARY, Lesson, LessonRun, lesson_by_key

    run = LessonRun(lesson_by_key("line_end_opc"))
    for result in run.run():
        print(result.index, result.ok, result.detail)

A lesson names a teaching case, the panels it needs and its steps; a step carries prose plus an `action` (what to do)
and a `check` (what makes it done), both short strings interpreted by :mod:`noviceopc.lessons.runner` and
:mod:`noviceopc.lessons.checks`. Keeping them as strings is what lets the CLI run a lesson headless today and the GUI
drive the same steps from a rail tomorrow, with the catalogue as the only source of truth.
"""
from __future__ import annotations

from .catalog import LESSONS, LIBRARY, lesson_by_key, library_of
from .checks import Verdict, evaluate
from .model import LEVELS, Lesson, Library, Step
from .progress import Progress
from .runner import ACTIONS, LessonRun, LessonState, StepResult, parse_action

__all__ = ["ACTIONS", "LESSONS", "LEVELS", "LIBRARY", "Lesson", "LessonRun", "LessonState", "Library", "Progress",
           "Step", "StepResult", "Verdict", "evaluate", "lesson_by_key", "library_of", "parse_action"]
