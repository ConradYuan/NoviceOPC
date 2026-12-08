"""Static checks: the project's own code must stay lint-clean and type-clean.

The vendored LithoMask kernel is excluded in pyproject.toml, so this only gates what we write.
Install the tools with ``pip install -e ".[dev]"``; the tests skip when they are absent."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _run(module: str, *args: str) -> subprocess.CompletedProcess:
    if importlib.util.find_spec(module) is None:
        pytest.skip(f"{module} is not installed")
    return subprocess.run([sys.executable, "-m", module, *args], cwd=ROOT, capture_output=True, text=True)


def test_ruff_is_clean():
    r = _run("ruff", "check", ".")
    assert r.returncode == 0, r.stdout + r.stderr


def test_mypy_is_clean():
    r = _run("mypy", "src/noviceopc")
    assert r.returncode == 0, r.stdout + r.stderr
