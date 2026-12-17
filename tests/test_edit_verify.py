"""Synthetic (no VPP_SAMPLE) tests of Editor fixes and the structural verifier."""
import os
import sqlite3

import pytest

from vpp_mcp import layout
from vpp_mcp.edit import Editor, _text_width, parse_attribute, parse_operation
from vpp_mcp.notation import Lst, Obj, Raw, dump, parse, ref
from vpp_mcp.project import Project, VppError, ref_id
from vpp_mcp.verify import verify

ROOT = 'rootModelElements:"rootModelElements":rootModelElements {\n\tChild=();\n}'
DIAGS = 'rootDiagrams:"rootDiagrams":rootDiagrams {\n\tChild=(\n\t\t<d1>\n\t);\n}'
DG = 'd1:"CD":ClassDiagram {\n\tpmCreateDateTime="1";\n\tdiagramPreviewData_id="p1";\n\tChild=NULL;\n}'
SCHEMA = """
create table MODEL_ELEMENT (ID, USER_ID, USER_ID_PARENT, MODEL_TYPE, PARENT_ID, NAME, DEFINITION, MIRROR_SOURCE, AUTHOR, CREATE_AT, LAST_MOD_AT);
create table DIAGRAM (ID, DIAGRAM_TYPE, PARENT_MODEL_ID, NAME, DEFINITION);
create table DIAGRAM_ELEMENT (ID, SHAPE_TYPE, DIAGRAM_ID, MODEL_ELEMENT_ID, COMPOSITE_MODEL_ELEMENT_ADDRESS, REF_MODEL_ELEMENT_ADDRESS, PARENT_ID, DEFINITION);
create table PROJECT_INFO (ID, NAME, DB_VERSION, PROJECT_VERSION, PROJECT_PATCH_NO, PROJECT_BUILD, TEAMWORK, DEFINITION, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION);
"""


def _skeleton(path):
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    c.execute("insert into DIAGRAM values ('d1','ClassDiagram',NULL,'CD',?)", (DG,))
    c.execute("insert into PROJECT_INFO (DB_VERSION, PROJECT_BUILD, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION) "
              "values ('1','b',?,?)", (ROOT, DIAGS))
    c.commit()
    c.close()


@pytest.fixture
def ed(tmp_path):
    f = str(tmp_path / "mini.vpp")
    _skeleton(f)
    e = Editor(f, author="me", seed=1)
    yield e
    e.close()


def _good(ed):
    ed.add_class("A", attributes=["-x : int"], x=40, y=40)
    ed.add_class("B", x=500, y=40)
    ed.add_relationship("association", "A", "B", source_multiplicity="1", target_multiplicity="0..*",
                        source_role="a", target_role="b")
    ed.commit()
    return ed.p.path


def _update_def(path, table, row_id, fn):
    c = sqlite3.connect(path)
    d = c.execute(f"select DEFINITION from {table} where ID=?", (row_id,)).fetchone()[0]
    s = d.decode("utf-8") if isinstance(d, (bytes, bytearray)) else d
    c.execute(f"update {table} set DEFINITION=? where ID=?", (fn(s), row_id))
    c.commit()
    c.close()


# ---------------------------------------------------------------- verifier
def test_verify_good_file_and_bad_ids(ed):
    path = _good(ed)
    assert verify(path) == []
    p = Project(path)
    try:
        aid = p.find_class("A").id
    finally:
        p.close()
    _update_def(path, "MODEL_ELEMENT", aid,
                lambda s: s.replace(f'{aid}:"A"', f'BADBADBADBADBAD0:"A"', 1))
    errs = verify(path)
    assert any("ID w nagłówku" in e for e in errs)


def test_verify_dangling_ref(ed):
    path = _good(ed)
    p = Project(path)
    try:
        aid = p.find_class("A").id
    finally:
        p.close()

    def add_dangling(s):
        o = parse(s)
        o.set("dangling", Raw("<deadbeefdeadbeef>"))
        return dump(o)

    _update_def(path, "MODEL_ELEMENT", aid, add_dangling)
    errs = verify(path)
    assert any("odwołanie" in e and "deadbeefdeadbeef" in e for e in errs)


def test_verify_noncanonical_notation(ed):
    path = _good(ed)
    p = Project(path)
    try:
        aid = p.find_class("A").id
    finally:
        p.close()
    _update_def(path, "MODEL_ELEMENT", aid, lambda s: s.replace("\n", "\r\n", 1))
    errs = verify(path)
    assert any("kanonicznym" in e for e in errs)


def test_verify_model_view_mismatch(ed):
    path = _good(ed)
    p = Project(path)
    try:
        aid = p.find_class("A").id
        shape = next(s for s in p.shapes_on("d1") if s.model == aid)
        sid = shape.id
    finally:
        p.close()
    _update_def(path, "MODEL_ELEMENT", aid,
                lambda s: s.replace(f'view="{sid}"', 'view="MISSINGVIEWID000"'))
    errs = verify(path)
    assert any("widok MISSINGVIEWID000 nie istnieje" in e for e in errs)

    # restore and break the DIAGRAM_ELEMENT -> MODEL_ELEMENT link instead
    p = Project(path)
    try:
        aid = p.find_class("A").id
        shape = next(s for s in p.shapes_on("d1") if s.model == aid)
        sid = shape.id
    finally:
        p.close()
    _update_def(path, "MODEL_ELEMENT", aid,
                lambda s: s.replace('view="MISSINGVIEWID000"', f'view="{sid}"'))
    c = sqlite3.connect(path)
    c.execute("update DIAGRAM_ELEMENT set MODEL_ELEMENT_ID=? where ID=?", ("MISSINGMODEL0000", sid))
    c.commit()
    c.close()
    errs = verify(path)
    assert any("element modelu MISSINGMODEL0000 nie istnieje" in e for e in errs)


# ---------------------------------------------------------------- parsing / members
def test_visibility_rejects_protected_and_package(ed):
    with pytest.raises(VppError):
        parse_attribute("#x : int")
    with pytest.raises(VppError):
        parse_attribute("~x : int")
    with pytest.raises(VppError):
        parse_operation("#f() : void")
    with pytest.raises(VppError):
        parse_operation("~g() : void")
    ed.add_class("A", x=40, y=40)
    with pytest.raises(VppError):
        ed.add_attribute("A", "#x : int")
    with pytest.raises(VppError):
        ed.add_operation("A", "~f() : void")
    assert "dodano atrybut" in ed.add_attribute("A", "+y : int")
    assert "dodano metodę" in ed.add_operation("A", "-f() : void")


def test_size_for_stereotypes_and_change_attribute_grows(ed):
    ed.add_class("A", attributes=["-x : int"], stereotypes=["LongStereotype", "Second"], x=40, y=40)
    d = ed.p.find_diagram("CD")
    cls = ed.p.find_class("A")
    sh = ed.p.shape_of(cls.id, d.id)
    _, _, w, h = ed.p.geometry(sh)
    assert h >= 60                                   # name + two stereotype lines
    assert w >= _text_width("«LongStereotype»")
    ed.change_attribute("A", "x", "-xVeryLongName : int")
    _, _, w2, _ = ed.p.geometry(sh)
    assert w2 >= _text_width("-xVeryLongName : int")


def test_type_text_preserves_nested_generics(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_attribute("A", "-m : Map<String, List<Danie>>")
    ed.commit()
    p = Project(ed.p.path)
    try:
        row = p.find_class("A")
        text = p.member_lines(row)["attributes"][0]["text"]
        assert text == "-m : Map<String, List<Danie>>"
    finally:
        p.close()


# ---------------------------------------------------------------- stereotypes
def test_stereotype_append_and_dangling_ref(ed):
    ed.add_class("A", stereotypes=["One"], x=40, y=40)
    ed.add_class("I", kind="interface", stereotypes=["Role"], x=300, y=40)
    res = ed.set_stereotype("A", ["Two"], append=True)
    assert "stereotyp" in res
    assert ed.p.user_stereotypes(ed.p.find_class("A")) == ["One", "Two"]
    ed.add_stereotype("A", "Three")
    ed.add_stereotype("A", "Three")
    assert ed.p.user_stereotypes(ed.p.find_class("A")) == ["One", "Two", "Three"]
    # structural Interface is kept when appending user stereotypes
    ed.set_stereotype("I", ["Extra"], append=True)
    assert ed.p.kind_of(ed.p.find_class("I")) == "interface"
    assert ed.p.user_stereotypes(ed.p.find_class("I")) == ["Role", "Extra"]
    # dangling stereotype ref must not crash set_stereotype
    cls = ed.p.find_class("A")
    cls.obj.get("stereotypes").items.append(ref("MISSINGSTEREOTYPE"[:16]))
    ed.set_stereotype("A", ["Four"], append=True)
    assert "Four" in ed.p.user_stereotypes(ed.p.find_class("A"))
    assert "MISSINGSTEREOTYPE"[:16] not in dump(cls.obj)


# ---------------------------------------------------------------- add_to_diagram / routing
def test_add_to_diagram_routes_new_and_preserves_existing(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=500, y=40)
    ed.add_relationship("association", "A", "B", diagram="CD")
    ed.add_class_diagram("D2")
    ed.add_class("C", diagram="D2", x=40, y=40)
    ed.add_relationship("association", "B", "C", diagram="D2")
    d = ed.p.find_diagram("CD")
    conns = [s for s in ed.p.shapes_on(d.id) if s.model_type == "Association"]
    assert len(conns) == 1
    manual = '"10,20;30,40;50,60;"'
    manual_text = "10,20;30,40;50,60;"
    conns[0].obj.set("_points", Raw(manual))
    conns[0].obj.set("connectorStyle", Raw("0"))
    ed.touch(conns[0])
    ed.commit()

    res = ed.add_to_diagram("CD", ["C"], route=True)
    assert "dodano klasy C" in res
    ed.commit()
    p = Project(ed.p.path)
    try:
        cd = p.find_diagram("CD")
        assocs = [s for s in p.shapes_on(cd.id) if s.model_type == "Association"]
        assert len(assocs) == 2
        old = [s for s in assocs if s.obj.text("_points") == manual_text]
        assert len(old) == 1 and old[0].obj.text("connectorStyle") == "0"   # manual route untouched
        new = [s for s in assocs if s.obj.text("_points") != manual_text]
        assert len(new) == 1
        assert new[0].obj.text("connectorStyle") == "0"
        raw = [tuple(int(v) for v in q.split(",")) for q in new[0].obj.text("_points").strip('"').split(";") if q]
        assert len(raw) >= 2
        fg = p.geometry(p.de[ref_id(new[0].obj.get("_fromShape").text)])
        tg = p.geometry(p.de[ref_id(new[0].obj.get("_toShape").text)])
        pts = [(fg[0] + raw[0][0], fg[1] + raw[0][1])]
        pts += [(fg[0] + x, fg[1] + y) for x, y in raw[1:-1]]
        pts += [(tg[0] + raw[-1][0], tg[1] + raw[-1][1])]
        for a, b in zip(pts, pts[1:]):
            assert a[0] == b[0] or a[1] == b[1]
    finally:
        p.close()
    assert verify(ed.p.path) == []


def test_auto_route_fallback_resets_only_failed_connector(ed, monkeypatch):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=500, y=40)
    ed.add_class("C", x=40, y=300)
    ed.add_relationship("association", "A", "B", diagram="CD")
    ed.add_relationship("association", "A", "C", diagram="CD")
    d = ed.p.find_diagram("CD")
    conns = [s for s in ed.p.shapes_on(d.id) if s.model_type == "Association"]
    assert len(conns) == 2
    for s in conns:
        s.obj.set("connectorStyle", Raw("0"))
        s.obj.set("roleARectangle", Lst([Raw("0"), Raw("0"), Raw("10"), Raw("10")]))
        s.obj.set("hasRoleAShape", Raw("T"))

    def fake_route(boxes, edges, **kw):
        return [
            {"points": [(40, 100), (40, 140), (300, 140), (300, 220)], "n0": (0, 1), "n1": (0, -1)},
            {"points": [(0, 0), (0, 0)], "n0": (0, 0), "n1": (0, 0), "straight": True},
        ]

    monkeypatch.setattr(layout, "route_edges", fake_route)
    res = ed.auto_route("CD")
    assert "1 z 2" in res
    first, second = conns
    assert first.obj.text("connectorStyle") == "0"              # routed connector not destroyed
    assert first.obj.get("hasRoleAShape") is None
    assert second.obj.text("connectorStyle") is None            # failed connector reset to straight
    assert second.obj.get("hasRoleAShape") is None              # stale label cleared


def test_reroute_recomputes_labels_for_straight_line(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=500, y=300)
    ed.add_relationship("association", "A", "B", source_multiplicity="1", source_role="a",
                        target_multiplicity="0..*", target_role="b", diagram="CD")
    ed.auto_route("CD")
    d = ed.p.find_diagram("CD")
    conn = next(s for s in ed.p.shapes_on(d.id) if s.model_type == "Association")
    assert conn.obj.text("connectorStyle") == "0"
    assert conn.obj.get("multiplicityBRectangle") is not None
    ed.move_class("A", 100, 100, "CD")
    assert conn.obj.text("connectorStyle") is None
    for k in ("hasMultiplicityAShape", "hasMultiplicityBShape", "hasRoleAShape", "hasRoleBShape"):
        assert conn.obj.text(k) == "T", k
    for k in ("multiplicityARectangle", "multiplicityBRectangle", "roleARectangle", "roleBRectangle"):
        assert isinstance(conn.obj.get(k), Lst), k
    # label rectangles are offsets from the line ends, so their centres must sit near the new straight line ends
    raw = [tuple(int(v) for v in q.split(",")) for q in conn.obj.text("_points").split(";") if q]
    assert len(raw) >= 2
    a_shape = ed.p.shape_of(ed.p.find_class("A").id, d.id)
    b_shape = ed.p.shape_of(ed.p.find_class("B").id, d.id)
    ga, gb = ed.p.geometry(a_shape), ed.p.geometry(b_shape)
    ends = {"A": (ga[0] + raw[0][0], ga[1] + raw[0][1]),
            "B": (gb[0] + raw[-1][0], gb[1] + raw[-1][1])}
    for tag, (ex, ey) in ends.items():
        for kind in ("multiplicity", "role"):
            rect = [int(x.text) for x in conn.obj.get(f"{kind}{tag}Rectangle").items]
            cx = ex + rect[0] + rect[2] / 2
            cy = ey + rect[1] + rect[3] / 2
            assert abs(cx - ex) <= 80 and abs(cy - ey) <= 80, (tag, kind, rect, ends[tag])


def test_cloned_class_shape_gets_fresh_nested_ids_and_keeps_key_order(ed):
    ed.add_class("A", x=40, y=40)
    d = ed.p.find_diagram("CD")
    src = ed.p.shape_of(ed.p.find_class("A").id, d.id)
    src.obj.set("interfaceBall", Raw("T"))
    src.obj.set("visibilityStyle", Raw("2"))                  # source styling must be inherited
    nid = ed.new_id()
    src.obj.set("NestedThing", Obj(nid, None, "Nested", []))
    ed.touch(src)
    ed.add_class("B", x=300, y=40)
    ed.commit()
    bsh = ed.p.shape_of(ed.p.find_class("B").id, d.id)
    assert bsh.obj.text("interfaceBall") == "F"
    assert bsh.obj.text("visibilityStyle") == "2"
    assert [k for k, _ in bsh.obj.entries] == [k for k, _ in src.obj.entries]
    nested = bsh.obj.get("NestedThing")
    assert isinstance(nested, Obj) and nested.id != nid
    assert src.obj.get("NestedThing").id == nid
    errs = verify(ed.p.path)
    assert not any("występuje" in e for e in errs)
    assert errs == []


def test_draw_relationships_handles_dangling_stereotype_list(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=500, y=40)
    ed.add_relationship("dependency", "A", "B", stereotype="use", diagram="CD")
    rel = next(r for r in ed.p.me.values() if r.model_type == "Usage")
    rel.obj.set("stereotypes", Lst([]))                 # key present but empty/dangling
    ed.add_class_diagram("D2")
    res = ed.add_to_diagram("D2", ["A", "B"])
    assert "relacje na diagramie: 1" in res
    d2 = ed.p.find_diagram("D2")
    assert any(s.model_type == "Usage" for s in ed.p.shapes_on(d2.id))


# ---------------------------------------------------------------- relationships / folders / commit
def test_add_relationship_with_off_diagram_class(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_class_diagram("D2")
    ed.add_class("B", diagram="D2", x=40, y=40)
    res = ed.add_relationship("association", "A", "B", source_role="a", target_role="b", diagram="CD")
    assert "Dodano association" in res
    assert "bez linii na diagramie CD" in res
    assert "klasa B nie jest na nim narysowana" in res
    d = ed.p.find_diagram("CD")
    assert not any(s.model_type == "Association" for s in ed.p.shapes_on(d.id))  # no half connector
    ed.commit()
    p = Project(ed.p.path)
    try:
        assert any(x["kind"] == "association" and x["from"]["class"] == "A" and x["to"]["class"] == "B"
                   for x in p.relationships())
    finally:
        p.close()
    assert verify(ed.p.path) == []
    # once the second class is drawn, the connector is created
    ed.add_to_diagram("CD", ["B"])
    ed.commit()
    p = Project(ed.p.path)
    try:
        cd = p.find_diagram("CD")
        assert any(s.model_type == "Association" for s in p.shapes_on(cd.id))
    finally:
        p.close()
    assert verify(ed.p.path) == []


def test_add_relationship_without_class_diagram_reports_it(ed, monkeypatch):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=300, y=40)

    def no_diagram():
        raise VppError("W projekcie nie ma diagramu klas.")

    monkeypatch.setattr(ed, "_default_class_diagram", no_diagram)
    res = ed.add_relationship("association", "A", "B")
    assert "Dodano association" in res
    assert "bez linii" in res and "brak diagramu klas" in res


def test_remove_relationship_guards_null_child_and_resolve_folder_slash(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=500, y=40)
    ed.add_relationship("association", "A", "B", diagram="CD")
    rel_id = next(r.id for r in ed.p.me.values() if r.model_type == "Association")
    d = ed.p.find_diagram("CD")
    d.obj.set("Child", Raw("NULL"))
    assert "Usunięto relację" in ed.remove_relationship(rel_id)
    for bad in ("///", "/", "  /  "):
        with pytest.raises(VppError):
            ed.resolve_folder(bad)


def test_commit_updates_parent_and_model_columns(ed):
    ed.add_class("A", x=40, y=40)
    ed.add_class("B", x=500, y=40)
    ed.add_relationship("association", "A", "B", diagram="CD")
    ed.commit()
    folder = ed.resolve_folder("F")
    cls = ed.p.find_class("A")
    cls.parent = folder.id
    ed.touch(cls)
    d = ed.p.find_diagram("CD")
    d.parent = folder.id
    ed.dirty_dg.add(d.id)
    shape = next(s for s in ed.p.shapes_on(d.id) if s.model_type == "Association")
    shape.model = ed.p.find_class("B").id
    ed.touch(shape)
    ed.commit()
    c = sqlite3.connect(ed.p.path)
    try:
        assert c.execute("select PARENT_ID from MODEL_ELEMENT where ID=?", (cls.id,)).fetchone()[0] == folder.id
        assert c.execute("select PARENT_MODEL_ID from DIAGRAM where ID=?", (d.id,)).fetchone()[0] == folder.id
        assert c.execute("select MODEL_ELEMENT_ID from DIAGRAM_ELEMENT where ID=?", (shape.id,)).fetchone()[0] \
            == ed.p.find_class("B").id
    finally:
        c.close()


def test_project_opens_path_with_special_characters(tmp_path):
    name = "proj#1.vpp" if os.name == "nt" else "proj#1?.vpp"
    path = str(tmp_path / name)
    _skeleton(path)
    e = Editor(path, author="me", seed=1)
    try:
        e.add_class("A", x=40, y=40)
        e.commit()
    finally:
        e.close()
    p = Project(path)
    try:
        assert p.find_class("A").name == "A"
    finally:
        p.close()
    assert verify(path) == []
