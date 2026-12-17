import json
import os
import sqlite3

import pytest

from vpp_mcp import server
from vpp_mcp.edit import Editor
from vpp_mcp.project import VppError


class _Ed:
    def __init__(self, path):
        pass

    def commit(self):
        pass

    def close(self):
        pass


def _run(tmp_path, monkeypatch, src_errs, tmp_errs):
    src = tmp_path / "a.vpp"
    src.write_bytes(b"x")
    out = tmp_path / "b.vpp"
    monkeypatch.setattr(server, "Editor", _Ed)
    monkeypatch.setattr(server, "is_open_in_vp", lambda p: False)
    monkeypatch.setattr(server, "verify",
                        lambda p, max_errors=50: list(tmp_errs if p.endswith(".mcp-tmp") else src_errs))
    res = server._write(str(src), str(out), False, lambda ed: ["ok"])
    return res, out


def test_preexisting_problems_ignored(tmp_path, monkeypatch):
    res, out = _run(tmp_path, monkeypatch, ["A"], ["A"])
    assert out.exists() and "1 problem" in res


def test_new_problem_blocks(tmp_path, monkeypatch):
    with pytest.raises(VppError) as e:
        _run(tmp_path, monkeypatch, ["A"], ["A", "B"])
    assert "B" in str(e.value) and "- A" not in str(e.value)
    assert not (tmp_path / "b.vpp").exists()
    assert not os.path.exists(str(tmp_path / "b.vpp.mcp-tmp"))


def test_duplicate_message_is_new_problem(tmp_path, monkeypatch):
    with pytest.raises(VppError):
        _run(tmp_path, monkeypatch, ["A"], ["A", "A"])


_ROOT = 'rootModelElements:"rootModelElements":rootModelElements {\n\tChild=NULL;\n}'
_DIAGS = 'rootDiagrams:"rootDiagrams":rootDiagrams {\n\tChild=(\n\t\t<d1>\n\t);\n}'
_DG = 'd1:"CD":ClassDiagram {\n\tpmCreateDateTime="1";\n\tdiagramPreviewData_id="p1";\n\tChild=NULL;\n}'


def _make_fixture(path):
    c = sqlite3.connect(str(path))
    c.executescript("""
create table MODEL_ELEMENT (ID, USER_ID, USER_ID_PARENT, MODEL_TYPE, PARENT_ID, NAME, DEFINITION, MIRROR_SOURCE, AUTHOR, CREATE_AT, LAST_MOD_AT);
create table DIAGRAM (ID, DIAGRAM_TYPE, PARENT_MODEL_ID, NAME, DEFINITION);
create table DIAGRAM_ELEMENT (ID, SHAPE_TYPE, DIAGRAM_ID, MODEL_ELEMENT_ID, COMPOSITE_MODEL_ELEMENT_ADDRESS, REF_MODEL_ELEMENT_ADDRESS, PARENT_ID, DEFINITION);
create table PROJECT_INFO (ID, NAME, DB_VERSION, PROJECT_VERSION, PROJECT_PATCH_NO, PROJECT_BUILD, TEAMWORK, DEFINITION, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION);""")
    c.execute("insert into DIAGRAM values ('d1','ClassDiagram',NULL,'CD',?)", (_DG,))
    c.execute("insert into PROJECT_INFO (DB_VERSION, PROJECT_BUILD, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION) "
              "values ('1','b',?,?)", (_ROOT, _DIAGS))
    c.commit()
    c.close()
    ed = Editor(str(path), author="tester", seed=1)
    for name in ("Order", "Order Service", "Customer", "Other", "Third"):
        ed.add_class(name, "class")
    ed.add_relationship("association", "Order Service", "Customer", target_role="order")
    ed.add_relationship("association", "Other", "Third", target_role="Order")
    ed.commit()
    ed.close()
    return str(path)


def test_class_and_relationship_filters_use_structured_endpoints(tmp_path):
    path = _make_fixture(tmp_path / "filter.vpp")
    info = json.loads(server.vpp_get_class(path, "Order Service"))
    assert len(info["relationships"]) == 1 and "Customer" in info["relationships"][0]
    order = json.loads(server.vpp_get_class(path, "Order"))
    assert order["relationships"] == []          # role "Order" on Other--Third is not the class Order
    listed = json.loads(server.vpp_list_relationships(path, "Order Service"))
    assert len(listed) == 1 and "Customer" in listed[0]["text"]
    assert json.loads(server.vpp_list_relationships(path, "Order")) == []


def test_apply_add_to_diagram_route_and_int_validation():
    class _Dummy:
        def __init__(self):
            self.calls = []

        def add_to_diagram(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return "ok"

        def auto_layout(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return "ok"

        def move_class(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return "ok"

    d = _Dummy()
    assert server._apply(d, {"op": "add_to_diagram", "diagram": "D", "classes": ["A"], "route": False}) == "ok"
    assert d.calls[-1][0][5] is False
    assert server._apply(d, {"op": "add_to_diagram", "diagram": "D", "classes": ["A"]}) == "ok"
    assert d.calls[-1][0][5] is True
    assert server._apply(d, {"op": "auto_layout", "steps": "50"}) == "ok"
    assert d.calls[-1][0][2] == 50
    for change in (
        {"op": "auto_layout", "steps": "abc"},
        {"op": "move_class", "class": "A", "x": "abc", "y": 1},
        {"op": "move_class", "class": "A", "x": 1, "y": "abc"},
    ):
        with pytest.raises(VppError):
            server._apply(d, change)
    assert '"route":true' in server.CHANGE_DOC
    assert '"like"' in server.CHANGE_DOC


def test_export_plantuml_missing_shape_model_is_vpp_error(tmp_path):
    path = _make_fixture(tmp_path / "export.vpp")
    c = sqlite3.connect(path)
    sid = c.execute("select ID from DIAGRAM_ELEMENT where SHAPE_TYPE='Class' limit 1").fetchone()[0]
    c.execute("update DIAGRAM_ELEMENT set MODEL_ELEMENT_ID='missing' where ID=?", (sid,))
    c.commit()
    c.close()
    res = server.vpp_export_plantuml(path, diagram="CD")
    assert res.startswith("BŁĄD") and "nieistniejący" in res
