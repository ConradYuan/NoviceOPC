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


def test_python_floor_is_311_everywhere():
    """Python 3.10 is unsupported: packaging metadata, ruff/mypy targets and the CI matrix all agree on 3.11."""
    import tomllib

    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["requires-python"] == ">=3.11"
    assert "Programming Language :: Python :: 3.10" not in config["project"]["classifiers"]
    assert config["tool"]["ruff"]["target-version"] == "py311"
    assert config["tool"]["mypy"]["python_version"] == "3.11"
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert 'python-version: ["3.11", "3.13"]' in ci
    assert '"3.10"' not in ci
