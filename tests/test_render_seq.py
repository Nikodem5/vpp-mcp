"""Smoke test of the sequence diagram renderer."""
import os

import pytest

from vpp_mcp.project import Project, VppError
from vpp_mcp.render_seq import render_sequence_diagram

DIAGRAMS = ["SD01 Place order", "SD02 Pay order"]


@pytest.mark.parametrize("name", DIAGRAMS)
def test_render_sequence_png(name, synthetic_vpp, tmp_path):
    from PIL import Image
    out = str(tmp_path / "sd.png")
    info = render_sequence_diagram(synthetic_vpp, name, out, scale=0.6)
    assert os.path.exists(out) and os.path.getsize(out) > 1000
    assert name in info
    with Image.open(out) as im:
        assert im.width > 200 and im.height > 200


def test_vp_like_children_and_errors(synthetic_vpp, tmp_path):
    out = str(tmp_path / "sd.png")
    render_sequence_diagram(synthetic_vpp, DIAGRAMS[0], out, scale=0.5, vp_like_children=True)
    assert os.path.exists(out)
    with pytest.raises(VppError):
        render_sequence_diagram(synthetic_vpp, DIAGRAMS[0], out, scale=5000)
    with pytest.raises(VppError):
        render_sequence_diagram(synthetic_vpp, "nie ma takiego diagramu", out)


@pytest.mark.sample
def test_render_sample_sequence(sample_vpp, tmp_path):
    p = Project(sample_vpp)
    try:
        ds = [d for d in p.dg.values() if d.model_type == "InteractionDiagram"]
    finally:
        p.close()
    if not ds:
        pytest.skip("sample has no sequence diagram")
    name = ds[0].name
    out = str(tmp_path / "sample_sd.png")
    info = render_sequence_diagram(sample_vpp, name, out, scale=0.6)
    assert os.path.exists(out) and os.path.getsize(out) > 1000 and name in info
