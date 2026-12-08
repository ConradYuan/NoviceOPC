"""Process-node presets: every node must anchor its own feature size and stay self-consistent."""
from __future__ import annotations

import numpy as np
import pytest

from noviceopc.anchor import anchored_model
from noviceopc.kernel.geometry import rectangle
from noviceopc.kernel.opc.common import ProcessModel
from noviceopc.kernel.optics import Imager, Source
from noviceopc.nodes import NODES, cached_process_model, node_by_key, node_matching
from noviceopc.preview import PreviewEngine


def _anchor_engine(n):
    """The node's own anchor feature: a line as tall as one kernel domain, so its ends sit outside the support."""
    pm = cached_process_model(n)
    half = n.kernel_nm / 2
    target = [rectangle(-n.anchor_cd / 2, -half, n.anchor_cd / 2, half)]
    return PreviewEngine(target, pm.imager, pm.resist, pm.tone, n.pixel, n.margin_for(max(n.anchor_cd, n.kernel_nm)))


@pytest.mark.parametrize("node", NODES, ids=lambda n: n.key)
def test_every_node_anchors_its_own_feature_size(node):
    """The threshold must make the node's own line print at its drawn width. Line ends and corners pull back by more
    than a search radius at the old nodes, so only the fragments in the middle of the long edges are checked."""
    eng = _anchor_engine(node)
    frame = eng.render()
    mid, normal = eng.fl.midpoints(), eng.fl.normals()
    middle = (np.abs(normal[:, 0]) > 0.99) & (np.abs(mid[:, 1]) < 0.25 * node.kernel_nm)
    assert middle.any()
    assert np.isfinite(frame.epe).all()
    assert np.abs(frame.epe[middle]).max() < 0.10 * node.anchor_cd
    assert 0.05 < eng.pm.resist.threshold < 0.95


def test_node_by_key():
    assert node_by_key("node_45").wavelength == 193.0
    with pytest.raises(KeyError):
        node_by_key("nope")


def test_node_matching_follows_the_optics():
    node = node_by_key("node_65")
    assert node_matching(node.imager()) is node
    assert node_matching(Imager(193.0, 1.20, Source.annular(0.6, 0.9))) is None      # same optics, dry instead of wet
    assert node_matching(Imager(193.0, 1.21, Source.annular(0.6, 0.9), n_image=1.44)) is None


def test_cutoff_pitch_is_the_optical_one():
    for n in NODES:
        assert n.cutoff_pitch == pytest.approx(n.imager().cutoff_pitch_dense)
    assert min(NODES, key=lambda n: n.cutoff_pitch).key == "node_22"


def test_margin_keeps_the_periodic_field_at_least_one_kernel_wide():
    for n in NODES:
        for extent in (n.anchor_cd, 4 * n.anchor_cd):
            assert extent + 2 * n.margin_for(extent) >= n.kernel_nm


def test_process_model_cache_is_reused():
    node = node_by_key("node_90")
    assert cached_process_model(node) is cached_process_model(node)


def test_anchored_model_agrees_with_the_vendored_anchor_on_193nm():
    """The vendored `ProcessModel.anchored` uses a fixed 2 um field, which is plenty at 193 nm; the kernel-sized field
    must not move the threshold there, or the two would disagree about the same optics."""
    for source, cd, shape in ((Source.conventional(0.5), 90.0, "line"),
                              (Source.quasar(0.5, 0.8), 150.0, "hole")):
        imager = Imager(193.0, 1.35, source)
        assert anchored_model(imager, cd, "clear_field", shape).resist.threshold == pytest.approx(
            ProcessModel.anchored(imager, cd, "clear_field", shape).resist.threshold, abs=1e-3)
