"""Course material as data: libraries, lessons, steps.

Nothing here touches Qt or the numerics, so the catalogue can be listed, validated and run by the CLI and by the tests
while the GUI is what draws it. A lesson names the case it teaches and the steps to walk; a step says what to show, what
to do (an action string, interpreted by :mod:`noviceopc.lessons.runner`) and what counts as done (a check string,
interpreted by :mod:`noviceopc.lessons.checks`).

The `panels` fields are how a lesson asks for its components: the window builds only the panels the lesson lists, which
is the whole point of putting the course in front of the user -- a beginner never sees the SRAF table.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..process.recipe import Text

LEVELS = ("intro", "core", "advanced")


@dataclass(frozen=True)
class Step:
    """One step of a lesson: a paragraph, an action that performs it and a check that says it happened.

    `action` and `check` are short strings, not callables, so the same step can drive the headless runner, the GUI's
    step rail and the CLI without importing any of them. `panels` are extra panels this step needs beyond the lesson's
    own list (a step that opens the process window asks for `window`)."""

    key: str
    title: Text
    body: Text
    action: str = "observe"
    check: str = "always"
    panels: tuple[str, ...] = ()
    hint: Text | None = None


@dataclass(frozen=True)
class Lesson:
    """A course card: one teaching case, the panels it needs, and the steps that walk through it.

    `node` overrides the case's own recipe with a process preset when the lesson is about a different scanner; None
    keeps the recipe the case ships with."""

    key: str
    title: Text
    summary: Text
    case: str
    steps: tuple[Step, ...]
    panels: tuple[str, ...] = ()
    node: str | None = None
    level: str = "intro"
    minutes: int = 10

    @property
    def all_panels(self) -> tuple[str, ...]:
        """Every panel this lesson needs, lesson-level first, in declaration order and without duplicates."""
        out: list[str] = []
        for key in self.panels + tuple(key for step in self.steps for key in step.panels):
            if key not in out:
                out.append(key)
        return tuple(out)


@dataclass(frozen=True)
class Library:
    """A shelf of the learning library: what the home screen groups its cards under."""

    key: str
    title: Text
    summary: Text
    lessons: tuple[Lesson, ...]
