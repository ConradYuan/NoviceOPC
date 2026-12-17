"""Process-node presets: every node must anchor its own feature size and stay self-consistent."""
from __future__ import annotations

import numpy as np
import pytest

from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.opc.common import ProcessModel
from noviceopc.kernel.optics import Imager, Source
from noviceopc.preview import PreviewEngine, engine_for
from noviceopc.process import (
    CASES,
    NODES,
    anchored_model,
    layout_extent,
    node_by_key,
    node_matching,
    resist_threshold,
)


def _anchor_engine(node):
    """The node's own anchor feature: a line as tall as one kernel domain, so its ends sit outside the support."""
    recipe = node.recipe_for()
    half = node.optics.kernel_nm / 2
    target = [rectangle(-node.anchor_cd / 2, -half, node.anchor_cd / 2, half)]
    return PreviewEngine(target, recipe.imager(), recipe.process_model().resist, recipe.tone, recipe.pixel,
                         recipe.margin_for(max(node.anchor_cd, node.optics.kernel_nm)))


@pytest.mark.parametrize("node", NODES, ids=lambda n: n.key)
def test_every_node_anchors_its_own_feature_size(node):
    """The threshold must make the node's own line print at its drawn width. Line ends and corners pull back by more
    than a search radius at the old nodes, so only the fragments in the middle of the long edges are checked."""
    eng = _anchor_engine(node)
    frame = eng.render()
    mid, normal = eng.fl.midpoints(), eng.fl.normals()
    middle = (np.abs(normal[:, 0]) > 0.99) & (np.abs(mid[:, 1]) < 0.25 * node.optics.kernel_nm)
    assert middle.any()
    assert np.isfinite(frame.epe).all()
    assert np.abs(frame.epe[middle]).max() < 0.10 * node.anchor_cd
    assert 0.05 < resist_threshold(eng.pm) < 0.95


def test_node_by_key():
    assert node_by_key("node_45").optics.wavelength == 193.0
    with pytest.raises(KeyError):
        node_by_key("nope")


def test_node_matching_follows_the_optics():
    node = node_by_key("node_65")
    assert node_matching(node.optics.imager()) is node
    # same optics, dry instead of wet
    assert node_matching(Imager(193.0, 1.20, Source.annular(0.6, 0.9))) is None
    assert node_matching(Imager(193.0, 1.21, Source.annular(0.6, 0.9), n_image=1.44)) is None


def test_cutoff_pitch_is_the_optical_one():
    for n in NODES:
        assert n.optics.cutoff_pitch == pytest.approx(n.optics.imager().cutoff_pitch_dense)
    assert min(NODES, key=lambda n: n.optics.cutoff_pitch).key == "node_22"


def test_margin_keeps_the_periodic_field_at_least_one_kernel_wide():
    for n in NODES:
        recipe = n.recipe_for()
        for extent in (n.anchor_cd, 4 * n.anchor_cd):
            assert extent + 2 * recipe.margin_for(extent) >= n.optics.kernel_nm


@pytest.mark.parametrize("node", NODES, ids=lambda n: n.key)
def test_every_node_and_case_model_fills_one_kernel_domain_on_both_axes(node):
    """The OPC model must take its margin from the layout, not the node's fixed 480 nm: on node_500 + isolated_line the
    field was 22x41 and every EPE saturated at +-150 nm. With margin_for on the shorter bounding-box side both axes
    hold a kernel domain and the model is the same field the preview (simulate/pw/GUI) uses."""
    for case in CASES:
        recipe = node.recipe_for(case.recipe.tone, case.recipe.anchor_shape)
        target = case.target()
        model = recipe.model_for(target)
        grid = model.grid_for(target)
        assert model.margin == pytest.approx(recipe.margin_for(layout_extent(target)))
        assert grid.nx * recipe.pixel >= recipe.optics.kernel_nm
        assert grid.ny * recipe.pixel >= recipe.optics.kernel_nm
        engine = engine_for(target, recipe)
        assert (engine.grid.nx, engine.grid.ny) == (grid.nx, grid.ny)
        assert engine.pm.margin == pytest.approx(model.margin)


def test_threshold_cache_is_reused():
    recipe = node_by_key("node_90").recipe_for()
    first = recipe.threshold()
    assert recipe.is_anchored()
    assert recipe.threshold() == first


def test_anchored_model_agrees_with_the_vendored_anchor_on_193nm():
    """The vendored `ProcessModel.anchored` uses a fixed 2 um field, which is plenty at 193 nm; the kernel-sized field
    must not move the threshold there, or the two would disagree about the same optics."""
    for source, cd, shape in ((Source.conventional(0.5), 90.0, "line"),
                              (Source.quasar(0.5, 0.8), 150.0, "hole")):
        imager = Imager(193.0, 1.35, source)
        assert resist_threshold(anchored_model(imager, cd, "clear_field", shape)) == pytest.approx(
            ProcessModel.anchored(imager, cd, "clear_field", shape).resist.threshold, abs=1e-3)
