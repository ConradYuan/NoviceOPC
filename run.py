"""Run NoviceOPC straight from this checkout, on Windows, Linux or macOS, without installing it.

    python run.py gui            start the editor
    python run.py demo           run the teaching cases
    python run.py nodes          list the process-node presets
    python run.py selftest       physics self-checks
    python run.py bench          drag-edge preview benchmark

This script needs nothing but the standard library, so any Python can start it. It then looks for an interpreter that
can import the runtime dependencies and hands over to ``python -m noviceopc`` with this checkout on ``PYTHONPATH``.

Set ``NOVICEOPC_PYTHON`` to skip the search and force a specific interpreter.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROBE = "import numpy, scipy, shapely, contourpy, gdstk, PySide6"
ENV_NAME = "noviceopc"


def _executable(stem: str) -> str:
    return stem + ".exe" if os.name == "nt" else stem


def _candidates() -> list[str]:
    """Interpreters worth trying, most specific first. The one running this script goes early: if it already has the
    dependencies, an activated environment is being used and no search is needed."""
    out = [os.environ.get("NOVICEOPC_PYTHON"), sys.executable]
    for base in (os.environ.get("CONDA_PREFIX"), os.environ.get("CONDA_ROOT"),
                 os.path.expanduser("~/miniconda3"), os.path.expanduser("~/anaconda3"),
                 os.path.expanduser("~/miniforge3"), os.path.expanduser("~/mambaforge")):
        if base:
            out.append(str(Path(base) / "envs" / ENV_NAME / _executable("python")))
    out += [shutil.which(name) for name in ("python3", "python", "py")]
    seen, unique = set(), []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def _works(python: str) -> bool:
    try:
        return subprocess.run([python, "-c", PROBE], capture_output=True).returncode == 0
    except OSError:
        return False


def main(argv: list[str]) -> int:
    for python in _candidates():
        if _works(python):
            env = dict(os.environ)
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT / "src"), env.get("PYTHONPATH")]))
            # not os.execv: replacing the process image crashes under Git Bash on Windows
            return subprocess.run([python, "-m", "noviceopc", *argv], env=env).returncode
    print("No Python with the NoviceOPC dependencies was found.", file=sys.stderr)
    print(f"Install them with:  {sys.executable} -m pip install -e {ROOT}", file=sys.stderr)
    print("or point NOVICEOPC_PYTHON at an interpreter that has them.", file=sys.stderr)
    return 9009


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
