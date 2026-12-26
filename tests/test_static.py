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


def test_the_license_is_the_upstream_mitnc_text():
    """MITNC-1.1 occupies the whole licence file: copy it verbatim, replace the copyright line, change nothing else."""
    import tomllib

    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT + No Capture License (MITNC-1.1)\n")
    for phrase in (
        "SPDX-License-Identifier: LicenseRef-MITNC-1.1",
        "Source-Available License (Not OSI Open Source)",
        "Copyright (c) 2026 NoviceOPC contributors",
        "2. NO CAPTURE EXCLUSION AND RESERVATION OF RIGHTS",
        "(a) Excluded Party.",
        "Asymmetric Research Restriction",
        "Asymmetric VIP Gating",
        "(b) Safe Harbors.",
        "3. DISCLAIMER.",
        'THE WORK IS PROVIDED "AS IS"',
    ):
        assert phrase in license_text, phrase
    assert "The Shop" not in license_text                       # the only edit upstream allows: the copyright line
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert config["project"]["license"] == "LicenseRef-MITNC-1.1"
    assert "LICENSE" in config["project"]["license-files"]
    third_party = (ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
    assert "MITNC-1.1" in third_party and "LICENSE-LITHOMASK" in third_party
    assert (ROOT / "src" / "noviceopc" / "kernel" / "LICENSE-LITHOMASK").is_file()
