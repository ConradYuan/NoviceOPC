"""Run slow pure computation off the UI thread and hand the result back on it.

The anchor simulation behind every case costs 0.7-2 s; run on the GUI thread it freezes the window with no feedback."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    finished = Signal(object, object)          # (result, exception)


class Task(QRunnable):
    def __init__(self, work: Callable[[], Any]):
        super().__init__()
        self._work = work
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result, error = self._work(), None
        except Exception as exc:                # noqa: BLE001 - handed to the caller, which reports it
            result, error = None, exc
        self.signals.finished.emit(result, error)


def submit(work: Callable[[], Any], on_finished: Callable[[Any, Exception | None], None]) -> Task:
    """Run `work` on the global thread pool; `on_finished(result, error)` is delivered on the calling thread.

    Keep the returned task referenced until it finishes: the signal object it owns has no Qt parent, so nothing else
    keeps it alive."""
    task = Task(work)
    task.signals.finished.connect(on_finished)
    QThreadPool.globalInstance().start(task)
    return task
