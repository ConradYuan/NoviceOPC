"""The experiment history as data: steps, the cursor, and what the step limit does to absolute indices.

The window keeps the comparison step by *index*, so a history that silently drops its oldest entry has to say so --
otherwise a comparison quietly drifts onto a different step."""
from __future__ import annotations

import numpy as np

from noviceopc.gui.history import History, Snapshot, step_title


def _snap(label: str, value: float) -> Snapshot:
    """A step whose mask differs from every other step by `value`: two identical masks are not two steps."""
    return Snapshot(step_title({"zh": label}), np.array([value]), value, value)


def _labels(history: History) -> list[str]:
    return [snapshot.label.render() for snapshot in history.entries]


def test_push_undo_and_redo_walk_the_cursor():
    history = History()
    assert history.current is None and not history.can_undo and not history.can_redo
    assert history.push(_snap("a", 0.0)) and history.index == 0
    assert not history.can_undo                                  # nothing before the first step
    assert history.push(_snap("b", 1.0))

    assert history.can_undo and not history.can_redo
    assert history.undo() is not None and history.current is not None
    assert history.current.label.render() == "a" and history.index == 0
    assert history.redo() is not None and history.current is not None
    assert history.current.label.render() == "b" and history.index == 1
    assert history.redo() is None                                # already at the end


def test_a_step_that_changes_nothing_is_not_recorded():
    history = History()
    history.push(_snap("a", 1.0))
    assert not history.push(_snap("same mask", 1.0))
    assert len(history) == 1 and history.current.label.render() == "a"


def test_a_step_taken_after_undo_drops_the_redo_tail():
    history = History()
    for i, label in enumerate(("a", "b", "c")):
        history.push(_snap(label, float(i)))
    history.go_to(0)
    assert history.push(_snap("d", 9.0))
    assert _labels(history) == ["a", "d"]
    assert not history.can_redo and history.index == 1


def test_the_limit_drops_from_the_front_and_counts_what_it_dropped():
    history = History(limit=2)
    history.push(_snap("a", 0.0))
    history.push(_snap("b", 1.0))
    assert history.trimmed == 0
    history.push(_snap("c", 2.0))
    assert _labels(history) == ["b", "c"]
    assert history.trimmed == 1                                  # an absolute index 0 no longer means "a"
    assert history.index == 1 and history.can_undo
    history.clear()
    assert history.trimmed == 0 and history.current is None


def test_reset_starts_over_and_forgets_the_trim_count():
    history = History(limit=1)
    history.push(_snap("a", 0.0))
    history.push(_snap("b", 1.0))
    assert history.trimmed == 1

    history.reset(_snap("initial mask", 0.0))
    assert _labels(history) == ["initial mask"]
    assert history.trimmed == 0 and history.index == 0


def test_go_to_refuses_an_index_that_is_not_there():
    history = History()
    history.push(_snap("a", 0.0))
    assert history.go_to(5) is None and history.index == 0
    assert history.go_to(-1) is None and history.index == 0
