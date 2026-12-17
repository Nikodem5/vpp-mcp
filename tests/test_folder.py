"""New diagrams inside Model folders (Model Explorer): PARENT_MODEL_ID, parentModel, _subDiagrams."""
import shutil
import sqlite3

import pytest

from vpp_mcp import server as S
from vpp_mcp.edit import Editor
from vpp_mcp.project import Project, VppError
from vpp_mcp.verify import verify


@pytest.fixture
def ed(fixture_vpp):
    e = Editor(fixture_vpp, author="me", seed=1)
    yield e
    e.close()


def test_folder_created_at_top_level_and_reused(ed):
    a = ed.resolve_folder("Diagramy")
    assert a.model_type == "Model" and a.parent is None
    assert "Diagramy" not in ed.p.root_list.get("Child").items       # refs, not names
    assert any(x.text == f"<{a.id}>" for x in ed.p.root_list.get("Child").items)
    assert ed.resolve_folder("Diagramy") is a
    with pytest.raises(VppError):
        ed.resolve_folder("  ")


def test_nested_path_and_ambiguity(ed):
    leaf = ed.resolve_folder("A/B")
    top = ed.p.me[leaf.parent]
    assert top.name == "A" and top.parent is None
    assert [x.text for x in top.obj.get("Child").items] == [f"<{top.id}:{leaf.id}>"]
    assert ed.resolve_folder("B") is leaf                       # a unique name is found anywhere
    other = ed.resolve_folder("C/B")
    assert other.id != leaf.id
    with pytest.raises(VppError) as e:
        ed.resolve_folder("B")
    assert "niejednoznaczny" in str(e.value)
    assert ed.resolve_folder("C/B") is other


def test_place_diagram_and_commit(ed):
    r = ed.add_class_diagram("W folderze", folder="Moje/Diagramy")
    assert "w folderze" in r
    ed.commit()
    p = Project(ed.p.path)
    try:
        d = p.find_diagram("W folderze")
        assert d.parent and p.me[d.parent].name == "Diagramy"
        fo = p.me[d.parent]
        assert [it.text for it in fo.obj.get("_subDiagrams").items] == [f'"{d.id}"']
        assert fo.obj.entries[0][0] == "_subDiagrams"
        assert d.obj.get("parentModel").text == f"<{fo.parent}:{fo.id}>"
        assert p.find_diagram("CD").parent is None
        con = sqlite3.connect(p.path)
        assert con.execute("select PARENT_MODEL_ID from DIAGRAM where ID=?", (d.id,)).fetchone()[0] == fo.id
        con.close()
    finally:
        p.close()


def test_class_diagram_copy_does_not_inherit_folder(ed):
    ed.add_class_diagram("A", folder="F")
    ed.add_class_diagram("B", like="A")
    b = ed.p.find_diagram("B")
    assert b.parent is None and not b.obj.has("parentModel")


def _run_folder_workflow(src, tmp_path):
    src_path = tmp_path / "src.vpp"
    shutil.copyfile(src, src_path)
    p = Project(str(src_path))
    try:
        existing = {r.name for r in p.me.values()} | {d.name for d in p.dg.values()}
    finally:
        p.close()
    suffix = ""
    while (f"FolderA{suffix}" in existing or f"FolderS{suffix}" in existing
           or f"Folder test{suffix}" in existing or f"CD folder test{suffix}" in existing):
        suffix += "X"
    cls_a, cls_s = f"FolderA{suffix}", f"FolderS{suffix}"
    folder, cd_name = f"Folder test{suffix}", f"CD folder test{suffix}"
    sd_name, frag_name = f"SD folder test{suffix}", f"Singleton folder test{suffix}"
    o1, o2, o3, o4 = (str(tmp_path / n) for n in ("1.vpp", "2.vpp", "3.vpp", "4.vpp"))
    sd = {"name": sd_name, "folder": folder,
          "participants": [{"actor": f"TesterFolderow{suffix}"}, {"name": "a", "class": cls_a}],
          "items": [{"type": "call", "from": f"TesterFolderow{suffix}", "to": "a", "operation": "go()"},
                    {"type": "return", "from": "a", "to": f"TesterFolderow{suffix}", "label": "ok"}]}
    for r in (S.vpp_edit_class_model(str(src_path), o1, [
            {"op": "add_class", "name": cls_a, "operations": ["+go() : void"]},
            {"op": "add_class", "name": cls_s},
            {"op": "add_class_diagram", "name": cd_name, "folder": folder},
            {"op": "add_to_diagram", "diagram": cd_name, "classes": [cls_a]}]),
              S.vpp_add_sequence_diagrams(o1, o2, [sd]),
              S.vpp_apply_pattern(o2, o3, "singleton", {"class": cls_s, "fragment_diagram": frag_name,
                                                         "fragment_folder": folder})):
        assert not r.startswith("BŁĄD"), r
    assert verify(o3) == [] or verify(o3) == verify(str(src_path))
    p = Project(o3)
    try:
        folders = [m for m in p.by_type("Model") if m.name == folder]
        assert len(folders) == 1
        fo = folders[0]
        names = {p.dg[x.text.strip('"')].name for x in fo.obj.get("_subDiagrams").items}
        assert names == {cd_name, sd_name, frag_name}
        assert all(p.dg[i].parent == fo.id for i in (x.text.strip('"') for x in fo.obj.get("_subDiagrams").items))
        sd_diag = p.find_diagram(sd_name)
        frame = p.me[sd_diag.obj.get("_rootFrame").text.strip("<>").split(":")[-1]]
        assert frame.parent == fo.id
    finally:
        p.close()
    assert not S.vpp_get_sequence_diagram(o3, sd_name).startswith("BŁĄD")
    r = S.vpp_delete_sequence_diagram(o3, o4, sd_name)
    assert not r.startswith("BŁĄD"), r
    p = Project(o4)
    try:
        fo = [m for m in p.by_type("Model") if m.name == folder][0]
        assert len(fo.obj.get("_subDiagrams").items) == 2
        assert not any(sd_name in (d.name or "") for d in p.dg.values())
    finally:
        p.close()


def test_diagrams_in_folder(fixture_vpp, tmp_path):
    _run_folder_workflow(fixture_vpp, tmp_path)


@pytest.mark.sample
def test_diagrams_in_folder_on_real_project(sample_vpp, tmp_path):
    _run_folder_workflow(sample_vpp, tmp_path)
