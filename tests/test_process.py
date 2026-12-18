"""Case library, demo command and the GUI strings (no Qt needed)."""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from noviceopc import process
from noviceopc.cli.demo import main as demo_main
from noviceopc.gui import i18n
from noviceopc.kernel.opc.common import ProcessModel
from noviceopc.preview import engine_for

GUI_DIR = Path(i18n.__file__).parent


def test_every_case_builds_an_engine():
    for case in process.CASES:
        eng = engine_for(case.target(), case.recipe)
        frame = eng.render()
        assert frame.aerial.shape == eng.grid.shape
        assert np.isfinite(frame.epe).all()
        assert len(frame.epe) == len(eng.fl.frags)


def test_contact_case_is_a_dark_field_hole():
    case = process.case_by_key("contact")
    eng = engine_for(case.target(), case.recipe)
    assert eng.pm.tone == "dark_field"
    assert eng.pm.inside_feature(np.array([1.0]), 0.3) == np.array([True])


def test_anchored_threshold_makes_the_anchor_feature_print_at_size():
    case = process.case_by_key("isolated_line")
    pm = case.process_model()
    assert isinstance(pm, ProcessModel)
    assert 0.05 < process.resist_threshold(pm) < 0.95
    frame = engine_for(case.target(), case.recipe).render()
    assert abs(frame.epe).max() < 20.0            # the anchor line is close to size, not 100 nm off


def test_threshold_cache_is_reused():
    case = process.case_by_key("dense_lines")
    first = case.recipe.threshold()
    assert case.recipe.is_anchored()
    assert case.recipe.threshold() == first


def test_the_anchored_threshold_is_defined_at_nominal_focus():
    """Defocus is an imaging condition, not a resist setting: anchoring it at the current focus makes one scan point
    and the canvas disagree, so the anchor must ignore it."""
    case = process.case_by_key("isolated_line")
    nominal = case.recipe.threshold()
    defocused = replace(case.recipe, optics=replace(case.recipe.optics, defocus_nm=60.0))
    assert defocused.threshold() == nominal
    assert defocused.is_anchored()
    assert process.resist_threshold(defocused.process_model()) == nominal


def test_unknown_case_raises():
    with pytest.raises(KeyError):
        process.case_by_key("nope")


def test_demo_runs_a_case(capsys):
    assert demo_main(["dense_lines", "--no-opc"]) == 0
    out = capsys.readouterr().out
    assert "[dense_lines]" in out and "EPE rms" in out


def test_demo_rejects_an_unknown_case(capsys):
    assert demo_main(["nope"]) == 2
    assert "unknown case" in capsys.readouterr().err


def test_ui_strings_cover_every_translated_key():
    literal, prefixes = set(), set()
    for path in GUI_DIR.rglob("*.py"):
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


# ------------------------------------------------------------------------------------------------ placing assists
def test_place_assists_returns_bars_on_the_layer_it_is_given():
    """The window asks for bars on a key that is not the target's, and gets exactly that."""
    case = process.case_by_key("isolated_line")
    target = case.target()
    key = process.assist_key(target, occupied=[(1, 0), (1, 1)])
    assert key == (1, 2)

    bars = process.place_assists(target, case.recipe.process_model(), width=36.0, max_bars=2, layer=key)
    assert bars, "an isolated line has free space beside it: bars are expected"
    assert {bar.key for bar in bars} == {key}
    assert all(min(bar.bbox[2] - bar.bbox[0], bar.bbox[3] - bar.bbox[1]) <= 36.0 for bar in bars)


def test_assist_key_reuses_an_assist_layer_already_beside_the_target():
    case = process.case_by_key("isolated_line")
    assert process.assist_key(case.target(), existing=[(1, 1)]) == (1, 1)
    assert process.assist_key(case.target(), occupied=[(1, 0)], existing=[]) == (1, 1)
    assert process.assist_key(case.target(), occupied=[(1, 0), (1, 1)], existing=[]) == (1, 2)



def test_place_rules_adds_several_rules_at_once():
    from noviceopc.process.sraf import SrafRule

    case = process.case_by_key("isolated_line")
    target, model, key = case.target(), case.recipe.process_model(), (1, 7)
    rules = [
        SrafRule("bar", space=150.0, width=90.0, sraf_width=40.0, length=0.0, extension=-30.0),
        SrafRule("bar", space=270.0, width=90.0, sraf_width=40.0, length=0.0, extension=-30.0),
        SrafRule("corner", space=20.0, width=90.0, sraf_width=40.0, length=0.0, extension=0.0),
        SrafRule("line_end", space=40.0, width=90.0, sraf_width=20.0, length=0.0, extension=10.0),
    ]
    polys = process.place_rules(target, model, rules, layer=key)
    assert all(p.key == key for p in polys)

    long_bars = [p for p in polys if abs((p.bbox[3] - p.bbox[1]) - 940.0) < 1e-6]
    assert len(long_bars) == 4                                 # two spaces x two long sides
    right = sorted((p.bbox[0] + p.bbox[2]) / 2.0 for p in long_bars if (p.bbox[0] + p.bbox[2]) / 2.0 > 0)
    assert right == pytest.approx([215.0, 335.0])              # 45 + space + sraf_width / 2

    squares = [p for p in polys if abs((p.bbox[2] - p.bbox[0]) - 40.0) < 1e-6
               and abs((p.bbox[3] - p.bbox[1]) - 40.0) < 1e-6]
    assert len(squares) == 4
    assert all(p.bbox[0] > 45.0 or p.bbox[2] < -45.0 for p in squares)

    ends = [p for p in polys if abs((p.bbox[2] - p.bbox[0]) - 110.0) < 1e-6
            and abs((p.bbox[3] - p.bbox[1]) - 20.0) < 1e-6]
    assert len(ends) == 2                                      # top and bottom line ends
    assert len(polys) == 10


def test_place_rules_honours_width_length_and_extension():
    from noviceopc.process.sraf import SrafRule

    case = process.case_by_key("isolated_line")
    target, model, key = case.target(), case.recipe.process_model(), (1, 7)
    too_small = process.place_rules(
        target, model, [SrafRule("corner", space=20.0, width=60.0, sraf_width=40.0)], layer=key)
    assert too_small == []                                     # 90 nm wide target does not match width <= 60

    grown = process.place_rules(
        target, model, [SrafRule("corner", space=20.0, width=90.0, sraf_width=40.0, extension=5.0)], layer=key)
    assert len(grown) == 4
    assert all(abs((p.bbox[2] - p.bbox[0]) - 45.0) < 1e-6 and abs((p.bbox[3] - p.bbox[1]) - 45.0) < 1e-6
               for p in grown)

    dots = process.place_rules(
        target, model, [SrafRule("dot", space=20.0, width=90.0, sraf_width=36.0)], layer=key)
    assert len(dots) == 4 and all(900.0 < p.area < 1100.0 for p in dots)


def test_place_rules_rejects_bad_rules_without_placing():
    from noviceopc.process.sraf import SrafRule

    case = process.case_by_key("isolated_line")
    target, model = case.target(), case.recipe.process_model()
    assert process.place_rules(target, model, []) == []
    with pytest.raises(ValueError):
        process.place_rules(target, model, [SrafRule(type="star")])
    with pytest.raises(ValueError):
        process.place_rules(target, model, [SrafRule(space=0.0)])


def test_width_filters_each_edge_by_its_local_target_cd():
    from shapely.ops import unary_union

    from noviceopc.kernel.geometry import Polygon, rectangle
    from noviceopc.process.sraf import SrafRule

    case = process.case_by_key("isolated_line")
    target, model, key = case.target(), case.recipe.process_model(), (1, 7)

    ends = process.place_rules(target, model, [SrafRule("line_end", 40.0, 90.0, 20.0, 0.0, 10.0)], layer=key)
    assert len(ends) == 2                                      # line-end edges report 90 nm (line width), not 1000 nm
    assert process.place_rules(target, model, [SrafRule("line_end", 40.0, 89.0, 20.0, 0.0, 10.0)], layer=key) == []

    # A merged T: its bounding box is 900 x 450, yet every edge borders a 90 nm arm, so width 90 still qualifies.
    bar = rectangle(-450.0, -45.0, 450.0, 45.0).to_shapely()
    stem = rectangle(-45.0, -405.0, 45.0, 0.0).to_shapely()
    merged = unary_union([bar, stem])
    shape = Polygon(np.asarray(merged.exterior.coords)[:-1], [], 1, 0)
    tee_model = case.recipe.model_for([shape])
    too_small = [SrafRule("bar", space=120.0, width=89.0, sraf_width=30.0, length=60.0)]
    exact = [SrafRule("bar", space=120.0, width=90.0, sraf_width=30.0, length=60.0)]
    assert process.place_rules([shape], tee_model, too_small, layer=key) == []
    placed = process.place_rules([shape], tee_model, exact, layer=key)
    assert len(placed) == 8                                    # all eight edges of the T qualify
