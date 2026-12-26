"""Where a learner got to: which lessons are finished and which step to resume at.

This is a small JSON file, not a settings store, so it stays Qt-free: the GUI writes it on every step, a test can point
`NOVICEOPC_PROGRESS` at a temporary file, and the CLI could read the same thing without importing a toolkit.

A missing or unreadable file is *not* an error -- a first run and a read-only home directory both have to work -- and a
write that fails is swallowed for the same reason: losing the tick on a card is not worth a dialog."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

VERSION = 1


def default_path() -> Path:
    """`$NOVICEOPC_PROGRESS`, or `~/.noviceopc/progress.json`."""
    override = os.environ.get("NOVICEOPC_PROGRESS")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".noviceopc" / "progress.json"


@dataclass
class Progress:
    """Finished lessons, plus the step each unfinished lesson should reopen at (1-based)."""

    completed: set[str] = field(default_factory=set)
    steps: dict[str, int] = field(default_factory=dict)

    def is_complete(self, key: str) -> bool:
        return key in self.completed

    def resume(self, key: str) -> int:
        """The 0-based step to open a lesson at: where the learner stopped, or the first one."""
        return max(0, self.steps.get(key, 1) - 1)

    def mark(self, key: str, step: int, total: int) -> bool:
        """Record that `step` (1-based) of a `total`-step lesson was finished; True when the lesson is now complete.

        Finishing the last step completes the lesson and drops the bookmark, so a replay starts from the first step;
        anything earlier just moves the bookmark."""
        if step >= total:
            self.completed.add(key)
            self.steps.pop(key, None)
            return True
        self.steps[key] = min(max(step, 1), total)
        return key in self.completed

    def as_dict(self) -> dict[str, object]:
        return {"version": VERSION, "completed": sorted(self.completed), "steps": dict(sorted(self.steps.items()))}

    @classmethod
    def from_dict(cls, data: object) -> Progress:
        """Read whatever the file holds: unknown keys and wrong types are skipped rather than raised on."""
        progress = cls()
        if not isinstance(data, dict):
            return progress
        done = data.get("completed")
        if isinstance(done, list):
            progress.completed = {str(key) for key in done}
        steps = data.get("steps")
        if isinstance(steps, dict):
            for key, value in steps.items():
                # JSON has no int/bool distinction to Python's isinstance: `true` is an int 1, and would resume a
                # lesson at step 1 for no reason.
                if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                    progress.steps[str(key)] = value
        return progress


def load(path: Path | None = None) -> Progress:
    """The saved progress, or an empty one when there is nothing readable at `path`."""
    target = path or default_path()
    try:
        with open(target, encoding="utf-8") as fh:
            return Progress.from_dict(json.load(fh))
    except (OSError, ValueError):
        return Progress()


def save(progress: Progress, path: Path | None = None) -> bool:
    """Write the progress atomically; False when the file could not be written (the GUI ignores that)."""
    target = path or default_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(progress.as_dict(), fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, target)
    except OSError:
        return False
    return True
