"""PNG preview of class diagrams."""
import pytest

pytest.importorskip("PIL")

from vpp_mcp.project import Project  # noqa: E402
from vpp_mcp.render import render_class_diagram  # noqa: E402


def test_render_main_diagram(synthetic_vpp, tmp_path):
    out = tmp_path / "d.png"
    info = render_class_diagram(synthetic_vpp, None, str(out), scale=0.5)
    p = Project(synthetic_vpp)
    try:
        d = max(p.class_diagrams(), key=lambda x: len([s for s in p.shapes_on(x.id) if s.model_type == "Class"]))
        n = len([s for s in p.shapes_on(d.id) if s.model_type == "Class" and s.parent is None])
    finally:
        p.close()
    assert out.exists() and out.stat().st_size > 1000
    assert f"{n} klas" in info and d.name in info


@pytest.mark.sample
def test_render_sample_diagram(sample_vpp, tmp_path):
    p = Project(sample_vpp)
    try:
        ds = p.class_diagrams()
    finally:
        p.close()
    if not ds:
        pytest.skip("sample has no class diagram")
    out = tmp_path / "sample.png"
    info = render_class_diagram(sample_vpp, ds[0].name, str(out), scale=0.5)
    assert out.exists() and out.stat().st_size > 1000 and ds[0].name in info
