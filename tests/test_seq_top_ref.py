"""A ref (Interaction Use) directly in the frame, outside any fragment."""
import pytest

import vpp_mcp.sequence as seq
from vpp_mcp.sequence import SD, convert_spec


class StubModel:
    def class_id(self, name):
        return 'c_' + name

    def resolve(self, cls_id, text):
        return cls_id, 'op', text


class StubEd:
    def __init__(self):
        self.n = 0

    def new_id(self):
        self.n += 1
        return 'id%d' % self.n

    def ts(self):
        return 0


def _spec(items):
    return {"name": "T7", "participants": [{"actor": "Customer"}, {"name": "order", "class": "Order"}], "items": items}


REF = {"type": "ref", "diagram": "Other", "covers": ["Customer", "order"]}


def test_top_level_ref_model_and_shape(monkeypatch):
    monkeypatch.setattr(seq, '_ED', StubEd())
    items = [REF, {"type": "opt", "guard": "g", "items": [REF]}, {"type": "call", "from": "Customer", "to": "order", "operation": "f()"}]
    sd = SD(StubModel(), convert_spec(_spec(items)), {"T7": "frame", "Other": "frame2"}, "mc")
    sd.run()
    sd.layout()
    me_rows, de_rows, _, _ = sd.build(None)
    top, inner = sd.occs
    assert top['operand'] is None and inner['operand'] is not None
    assert top['top'] < sd.frags[0]['top'] < inner['top']
    assert top['w'] > inner['w']                                    # no operand padding at the top level
    me = {r[0]: r for r in me_rows}
    assert me[top['id']][2] == sd.frame and me[inner['id']][2] == inner['operand']['id']
    assert '<%s:%s>' % (sd.frame, top['id']) in me[sd.frame][4]      # listed in the frame's Child
    assert inner['id'] not in me[sd.frame][4]
    shape = next(r[5] for r in de_rows if r[0] == top['de'])
    assert 'metaModelElement=<%s:%s>;' % (sd.frame, top['id']) in shape and '_parent' not in shape


def test_top_level_ref_end_to_end(fixture_vpp, tmp_path):
    from vpp_mcp import server
    from vpp_mcp.project import Project
    from vpp_mcp.sequence import describe_sequence_diagram
    from vpp_mcp.verify import verify
    spec = {"name": "T7 ref at start", "participants": [{"actor": "Customer"}, {"name": "order", "class": "Order"}],
            "items": [{"type": "ref", "diagram": "SD02 Pay order", "covers": ["Customer", "order"]},
                      {"type": "opt", "guard": "g", "items": [{"type": "ref", "diagram": "SD01 Place order",
                                                              "covers": ["Customer", "order"]}]}]}
    out, out2 = str(tmp_path / "o.vpp"), str(tmp_path / "o2.vpp")
    res = server.vpp_add_sequence_diagrams(fixture_vpp, out, [spec])
    assert "2 ref" in res and not res.startswith("BŁĄD"), res
    assert verify(out) == []
    p = Project(out)
    try:
        d = describe_sequence_diagram(p, spec["name"])
    finally:
        p.close()
    assert d["refs"] == ["SD01 Place order (operand)", "SD02 Pay order (frame)"]
    server.vpp_delete_sequence_diagram(out, out2, spec["name"])
    assert verify(out2) == []


@pytest.mark.sample
def test_sample_top_level_ref(sample_vpp, tmp_path):
    from vpp_mcp import server
    from vpp_mcp.project import Project
    from vpp_mcp.sequence import describe_sequence_diagram
    from vpp_mcp.verify import verify
    p = Project(sample_vpp)
    try:
        classes = p.classifiers()
        sds = [d for d in p.dg.values() if d.model_type == "InteractionDiagram"]
        existing = {d.name for d in p.dg.values()}
    finally:
        p.close()
    if not classes or not sds:
        pytest.skip("sample needs a class and a sequence diagram")
    target = sds[0].name
    name = "Track D top ref"
    while name in existing:
        name += "X"
    spec = {"name": name, "participants": [{"actor": "TrackDActor"}, {"name": "obj", "class": classes[0].name}],
            "items": [{"type": "ref", "diagram": target, "covers": ["TrackDActor", "obj"]},
                      {"type": "opt", "guard": "g", "items": [{"type": "ref", "diagram": target,
                                                              "covers": ["TrackDActor", "obj"]}]}]}
    out, out2 = str(tmp_path / "o.vpp"), str(tmp_path / "o2.vpp")
    res = server.vpp_add_sequence_diagrams(sample_vpp, out, [spec])
    assert "2 ref" in res and not res.startswith("BŁĄD"), res
    assert verify(out) == [] or verify(out) == verify(sample_vpp)
    p = Project(out)
    try:
        d = describe_sequence_diagram(p, name)
    finally:
        p.close()
    assert set(d["refs"]) == {f"{target} (frame)", f"{target} (operand)"}
    server.vpp_delete_sequence_diagram(out, out2, name)
    assert verify(out2) == [] or verify(out2) == verify(sample_vpp)
