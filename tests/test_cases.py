"""Case library, demo command and the GUI strings (no Qt needed)."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest

from noviceopc import cases as cases_mod
from noviceopc.demo import main as demo_main
from noviceopc.gui import i18n
from noviceopc.kernel.opc.common import ProcessModel

GUI_DIR = Path(cases_mod.__file__).parent / "gui"


def test_every_case_builds_an_engine():
    for case in cases_mod.CASES:
        eng = cases_mod.engine_for(case)
        frame = eng.render()
        assert frame.aerial.shape == eng.grid.shape
        assert np.isfinite(frame.epe).all()
        assert len(frame.epe) == len(eng.fl.frags)


def test_contact_case_is_a_dark_field_hole():
    eng = cases_mod.engine_for(cases_mod.case_by_key("contact"))
    assert eng.pm.tone == "dark_field"
    assert eng.pm.inside_feature(np.array([1.0]), 0.3) == np.array([True])


def test_anchored_threshold_makes_the_anchor_feature_print_at_size():
    case = cases_mod.case_by_key("isolated_line")
    pm = cases_mod.cached_process_model(case)
    assert isinstance(pm, ProcessModel)
    assert 0.05 < pm.resist.threshold < 0.95
    eng = cases_mod.engine_for(case)
    frame = eng.render()
    assert abs(frame.epe).max() < 20.0            # the anchor line is close to size, not 100 nm off


def test_process_model_cache_is_reused():
    case = cases_mod.case_by_key("dense_lines")
    assert cases_mod.cached_process_model(case) is cases_mod.cached_process_model(case)


def test_unknown_case_raises():
    with pytest.raises(KeyError):
        cases_mod.case_by_key("nope")


def test_demo_runs_a_case(capsys):
    assert demo_main(["dense_lines", "--no-opc"]) == 0
    out = capsys.readouterr().out
    assert "[dense_lines]" in out and "EPE rms" in out


def test_demo_rejects_an_unknown_case(capsys):
    assert demo_main(["nope"]) == 2
    assert "unknown case" in capsys.readouterr().err


def test_ui_strings_cover_every_translated_key():
    literal, prefixes = set(), set()
    for path in GUI_DIR.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        literal.update(re.findall(r'tr\(\s*"([a-z0-9_.]+)"\s*\)', text))
        prefixes.update(re.findall(r'tr\(\s*f"([a-z0-9_.]+)\{', text))
    assert literal and prefixes
    for lang in i18n.LANGUAGES:
        strings = i18n.STRINGS[lang]
        missing = sorted(k for k in literal if k not in strings)
        missing += sorted(p for p in prefixes if not any(k.startswith(p) for k in strings))
        assert not missing, f"{lang} is missing {missing}"
    assert set(i18n.ZH) == set(i18n.EN)


def test_language_switch():
    i18n.set_language("zh")
    assert i18n.tr("tool.edit") == "拖边"
    i18n.set_language("en")
    assert i18n.tr("tool.edit") == "Drag edges"
    i18n.set_language("zh")
    with pytest.raises(ValueError):
        i18n.set_language("fr")
