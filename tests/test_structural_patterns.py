"""Structural design patterns (Adapter, Facade, Decorator, Composite) and pattern infrastructure fixes.

Every test builds a small synthetic .vpp (no VPP_SAMPLE), applies changes and checks that verify() reports no problems.
"""
import json
import sqlite3

import pytest

from vpp_mcp import server
from vpp_mcp.edit import Editor
from vpp_mcp.patterns import ALIASES, PATTERNS, apply_pattern, describe_patterns, pattern_key
from vpp_mcp.project import Project, VppError
from vpp_mcp.verify import verify

ROOT = 'rootModelElements:"rootModelElements":rootModelElements {\n\tChild=NULL;\n}'
DIAGS = 'rootDiagrams:"rootDiagrams":rootDiagrams {\n\tChild=(\n\t\t<d1>\n\t);\n}'
DG = ('d1:"CD":ClassDiagram {\n\tpmCreateDateTime="1";\n\tdiagramPreviewData_id="p1";\n\tChild=NULL;\n}')
BASE_CLASSES = [
    ("TargetInterface", "interface", ["+request() : void", "+other(x : int) : String"]),
    ("Adaptee", "class", ["+specificRequest() : String"]),
    ("SubsystemA", "class", None),
    ("SubsystemB", "class", None),
    ("Component", "interface", ["+operation() : void"]),
    ("ConcreteComponent", "class", None),
    ("LeafA", "class", None),
    ("LeafB", "class", None),
    ("Client", "class", None),
]


def _make_vpp(path, extra_classes=()):
    c = sqlite3.connect(str(path))
    c.executescript("""
create table MODEL_ELEMENT (ID, USER_ID, USER_ID_PARENT, MODEL_TYPE, PARENT_ID, NAME, DEFINITION, MIRROR_SOURCE, AUTHOR, CREATE_AT, LAST_MOD_AT);
create table DIAGRAM (ID, DIAGRAM_TYPE, PARENT_MODEL_ID, NAME, DEFINITION);
create table DIAGRAM_ELEMENT (ID, SHAPE_TYPE, DIAGRAM_ID, MODEL_ELEMENT_ID, COMPOSITE_MODEL_ELEMENT_ADDRESS, REF_MODEL_ELEMENT_ADDRESS, PARENT_ID, DEFINITION);
create table PROJECT_INFO (ID, NAME, DB_VERSION, PROJECT_VERSION, PROJECT_PATCH_NO, PROJECT_BUILD, TEAMWORK, DEFINITION, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION);""")
    c.execute("insert into DIAGRAM values ('d1','ClassDiagram',NULL,'CD',?)", (DG,))
    c.execute("insert into PROJECT_INFO (DB_VERSION, PROJECT_BUILD, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION) "
              "values ('1','b',?,?)", (ROOT, DIAGS))
    c.commit()
    c.close()
    ed = Editor(str(path), author="tester", seed=1)
    for name, kind, operations in list(BASE_CLASSES) + list(extra_classes):
        ed.add_class(name, kind, operations=list(operations) if operations else None)
    ed.commit()
    ed.close()
    assert verify(str(path)) == []
    return str(path)


def _apply(path, name, params):
    ed = Editor(path, author="tester", seed=42)
    try:
        log = apply_pattern(ed, name, params)
        ed.commit()
    finally:
        ed.close()
    assert verify(path) == []
    return log


def _relations(path):
    p = Project(path)
    try:
        return p.relationships()
    finally:
        p.close()


def _rel_texts(path):
    return {x["text"] for x in _relations(path)}


def _class_info(path, name):
    p = Project(path)
    try:
        row = p.find_class(name)
        return {"kind": p.kind_of(row), "stereotypes": p.user_stereotypes(row), **p.member_lines(row)}
    finally:
        p.close()


def test_adapter_object_mode_existing_classes_and_fragment(tmp_path):
    path = _make_vpp(tmp_path / "adapter.vpp")
    log = _apply(path, "adapter", {"target": "TargetInterface", "adaptee": "Adaptee", "client": "Client",
                                   "fragment_diagram": "Adapter: po"})
    rels = _rel_texts(path)
    assert "TargetInterfaceAdapter ..|> TargetInterface" in rels
    assert any(x["kind"] == "association" and x["from"]["class"] == "TargetInterfaceAdapter"
               and x["to"]["class"] == "Adaptee" for x in _relations(path))
    assert "Client ..> TargetInterface «use»" in rels
    adapter = _class_info(path, "TargetInterfaceAdapter")
    assert adapter["kind"] == "class"
    assert {o["text"] for o in adapter["operations"]} >= {"+request() : void", "+other(x : int) : String"}
    assert _class_info(path, "TargetInterface")["stereotypes"] == ["Cel"]
    assert _class_info(path, "Adaptee")["stereotypes"] == ["Adaptowany"]
    assert adapter["stereotypes"] == ["Adapter"]
    assert "Klient: Client" in log[-1]
    p = Project(path)
    try:
        frag = p.find_diagram("Adapter: po", "ClassDiagram")
        names = {p.me[s.model].name for s in p.shapes_on(frag.id) if s.model_type == "Class"}
        assert {"TargetInterface", "Adaptee", "TargetInterfaceAdapter", "Client"} <= names
        connectors = [s for s in p.shapes_on(frag.id) if s.model_type != "Class" and s.parent is None]
        assert connectors and all(s.obj.text("connectorStyle") == "0" for s in connectors)
    finally:
        p.close()


def test_adapter_class_mode_new_classes_mapping_and_english(tmp_path):
    path = _make_vpp(tmp_path / "adapter_class.vpp")
    _apply(path, "adapter", {
        "target": "NewTarget", "adaptee": "NewAdaptee", "adapter": "ClassAdapter", "mode": "class",
        "language": "en", "target_kind": "abstract class",
        "target_operations": ["+request() : void", "+other(x : int) : String"],
        "adaptee_operations": ["+legacy() : void"],
        "operations": {"request": "doRequest"}})
    rels = _rel_texts(path)
    assert "ClassAdapter --|> NewTarget" in rels
    assert "ClassAdapter --|> NewAdaptee" in rels
    assert not any(x["kind"] == "association" and x["from"]["class"] == "ClassAdapter" for x in _relations(path))
    adapter = _class_info(path, "ClassAdapter")
    assert {o["text"] for o in adapter["operations"]} == {"+doRequest() : void"}
    assert _class_info(path, "NewTarget")["kind"] == "abstract class"
    assert _class_info(path, "NewTarget")["stereotypes"] == ["Target"]
    assert _class_info(path, "NewAdaptee")["stereotypes"] == ["Adaptee"]
    assert any(o["text"] == "+legacy() : void" for o in _class_info(path, "NewAdaptee")["operations"])


def test_adapter_object_mode_accepts_raw_operations_and_new_adaptee(tmp_path):
    path = _make_vpp(tmp_path / "adapter_new.vpp")
    _apply(path, "adapter", {"target": "TargetInterface", "adaptee": "BrandNewAdaptee",
                             "operations": ["request", "+custom() : void"]})
    adapter = _class_info(path, "TargetInterfaceAdapter")
    texts = {o["text"] for o in adapter["operations"]}
    assert {"+request() : void", "+custom() : void"} <= texts
    assert _class_info(path, "BrandNewAdaptee")["kind"] == "class"
    assert any(x["kind"] == "association" and x["to"]["class"] == "BrandNewAdaptee" for x in _relations(path))


def test_adapter_errors(tmp_path):
    path = _make_vpp(tmp_path / "adapter_err.vpp")
    ed = Editor(path, author="tester", seed=2)
    try:
        cases = [
            ({"adaptee": "Adaptee"}, "target"),
            ({"target": "TargetInterface", "adaptee": "Adaptee", "mode": "bad"}, "mode"),
            ({"target": "TargetInterface", "adaptee": "Component", "mode": "class"}, "interfejsem"),
            ({"target": "TargetInterface", "adaptee": "Adaptee", "operations": ["missing"]}, "nie ma metody"),
            ({"target": "TargetInterface", "adaptee": "Adaptee", "operations": {"missing": "x"}}, "nie ma metody"),
            ({"target": "TargetInterface", "adaptee": "Adaptee", "unknown": 1}, "nieznane parametry"),
        ]
        for params, needle in cases:
            with pytest.raises(VppError) as e:
                apply_pattern(ed, "adapter", params)
            assert needle in str(e.value)
    finally:
        ed.close()
    assert verify(path) == []


def test_facade_association_operations_client_and_new_subsystem(tmp_path):
    path = _make_vpp(tmp_path / "facade.vpp")
    log = _apply(path, "fasada", {"facade": "FasadaZamowien", "subsystems": ["SubsystemA", "NewSubsystem"],
                                  "operations": ["+zlozZamowienie() : void"], "relationship": "association",
                                  "client": "Client"})
    facade = _class_info(path, "FasadaZamowien")
    assert facade["kind"] == "class"
    assert [o["text"] for o in facade["operations"]] == ["+zlozZamowienie() : void"]
    assert facade["stereotypes"] == ["Fasada"]
    assert _class_info(path, "SubsystemA")["stereotypes"] == ["Podsystem"]
    assert _class_info(path, "NewSubsystem")["stereotypes"] == ["Podsystem"]
    rels = _relations(path)
    assert any(x["kind"] == "association" and x["from"]["class"] == "FasadaZamowien"
               and x["to"]["class"] == "SubsystemA" for x in rels)
    assert any(x["kind"] == "association" and x["from"]["class"] == "FasadaZamowien"
               and x["to"]["class"] == "NewSubsystem" for x in rels)
    assert "Client ..> FasadaZamowien «use»" in _rel_texts(path)
    assert "Klient: Client" in log[-1]


def test_facade_default_dependency(tmp_path):
    path = _make_vpp(tmp_path / "facade_dep.vpp")
    _apply(path, "facade", {"facade": "Fasada", "subsystems": ["SubsystemA", "SubsystemB"]})
    rels = [x for x in _relations(path) if x["kind"] == "dependency"]
    assert {(x["from"], x["to"]) for x in rels} == {("Fasada", "SubsystemA"), ("Fasada", "SubsystemB")}
    assert all(x["stereotype"] == "use" for x in rels)


def test_facade_errors(tmp_path):
    path = _make_vpp(tmp_path / "facade_err.vpp")
    ed = Editor(path, author="tester", seed=2)
    try:
        for params, needle in [
            ({"facade": "Fasada"}, "subsystems"),
            ({"facade": "SubsystemA", "subsystems": ["SubsystemB"]}, "już istnieje"),
            ({"facade": "Fasada", "subsystems": ["SubsystemA"], "relationship": "composition"}, "relationship"),
            ({"facade": "Fasada", "subsystems": "SubsystemA", "client": "Fasada"}, "klient"),
        ]:
            with pytest.raises(VppError) as e:
                apply_pattern(ed, "facade", params)
            assert needle in str(e.value)
    finally:
        ed.close()
    assert verify(path) == []


def test_decorator_pattern(tmp_path):
    path = _make_vpp(tmp_path / "decorator.vpp")
    log = _apply(path, "dekorator", {
        "component": "Component", "concrete_components": ["ConcreteComponent", "NewConcreteComponent"],
        "decorator": "Dekorator", "concrete_decorators": ["DekoratorA", "DekoratorB"]})
    rels = _relations(path)
    assert "Dekorator ..|> Component" in _rel_texts(path)
    assert any(x["kind"] == "aggregation" and x["from"]["class"] == "Dekorator"
               and x["to"]["class"] == "Component" and x["to"]["multiplicity"] == "1" for x in rels)
    assert "ConcreteComponent ..|> Component" in _rel_texts(path)
    assert "NewConcreteComponent ..|> Component" in _rel_texts(path)
    assert "DekoratorA --|> Dekorator" in _rel_texts(path)
    assert "DekoratorB --|> Dekorator" in _rel_texts(path)
    assert _class_info(path, "Component")["stereotypes"] == ["Komponent"]
    assert _class_info(path, "ConcreteComponent")["stereotypes"] == ["Konkretny komponent"]
    assert _class_info(path, "NewConcreteComponent")["stereotypes"] == ["Konkretny komponent"]
    assert _class_info(path, "Dekorator")["kind"] == "abstract class"
    assert _class_info(path, "Dekorator")["stereotypes"] == ["Dekorator"]
    assert _class_info(path, "DekoratorA")["stereotypes"] == ["Konkretny dekorator"]
    assert "Komponent: Component" in log[-1]


def test_composite_pattern_default_and_custom_operations(tmp_path):
    path = _make_vpp(tmp_path / "composite.vpp")
    _apply(path, "kompozyt", {"component": "Component", "leaves": ["LeafA", "LeafB", "NewLeaf"],
                              "composite": "Kompozyt"})
    rels = _relations(path)
    assert "Kompozyt ..|> Component" in _rel_texts(path)
    assert "LeafA ..|> Component" in _rel_texts(path)
    assert "LeafB ..|> Component" in _rel_texts(path)
    assert "NewLeaf ..|> Component" in _rel_texts(path)
    agg = [x for x in rels if x["kind"] == "aggregation" and x["from"]["class"] == "Kompozyt"]
    assert len(agg) == 1 and agg[0]["to"]["class"] == "Component" and agg[0]["to"]["multiplicity"] == "0..*"
    comp = _class_info(path, "Kompozyt")
    assert {o["text"].split("(")[0] for o in comp["operations"]} == {"+dodajDziecko", "+usunDziecko", "+pobierzDziecko"}
    assert _class_info(path, "Component")["stereotypes"] == ["Komponent"]
    assert _class_info(path, "LeafA")["stereotypes"] == ["Liść"]
    assert _class_info(path, "NewLeaf")["stereotypes"] == ["Liść"]
    assert comp["stereotypes"] == ["Kompozyt"]


def test_composite_english_label_and_operation_override(tmp_path):
    path = _make_vpp(tmp_path / "composite_en.vpp", extra_classes=[("NewComponent", "interface", ["+method() : void"])])
    _apply(path, "composite", {"component": "NewComponent", "leaves": ["NewLeaf"],
                               "operations": ["+attach(part : NewComponent) : void"], "language": "en"})
    comp = _class_info(path, "NewComponentComposite")
    assert [o["text"] for o in comp["operations"]] == ["+attach(part : NewComponent) : void"]
    assert comp["stereotypes"] == ["Composite"]
    assert _class_info(path, "NewComponent")["stereotypes"] == ["Component"]
    assert _class_info(path, "NewLeaf")["stereotypes"] == ["Leaf"]
    rels = _relations(path)
    assert any(x["kind"] == "aggregation" and x["to"]["class"] == "NewComponent"
               and x["to"]["multiplicity"] == "0..*" and x["to"]["role"] == "children" for x in rels)


def test_mark_preserves_existing_stereotypes(tmp_path):
    path = _make_vpp(tmp_path / "additive.vpp",
                     extra_classes=[("AbstractComp", "abstract class", None)])
    ed = Editor(path, author="tester", seed=2)
    ed.add_stereotype("AbstractComp", "OldRole")
    ed.commit()
    ed.close()
    _apply(path, "composite", {"component": "AbstractComp", "leaves": ["NewLeaf"], "composite": "Tree"})
    comp = _class_info(path, "AbstractComp")
    assert set(comp["stereotypes"]) == {"OldRole", "Komponent"}
    assert "NewLeaf --|> AbstractComp" in _rel_texts(path)
    assert "Tree --|> AbstractComp" in _rel_texts(path)


def test_builder_product_without_constructor(tmp_path):
    path = _make_vpp(tmp_path / "builder.vpp", extra_classes=[("BareProduct", "class", None)])
    _apply(path, "builder", {
        "product": "BareProduct", "steps": ["+setA(a : int) : void"],
        "product_constructor": "+BareProduct(name : String)",
        "builder": "BareProductBuilder", "concrete_builder": "ConcreteBareProductBuilder",
        "director": "BareProductDirector"})
    product = _class_info(path, "BareProduct")
    ctors = [o for o in product["operations"] if o["constructor"]]
    assert len(ctors) == 1 and ctors[0]["text"] == "+BareProduct(name : String)"


def test_factory_method_abstract_method_created_directly(tmp_path):
    path = _make_vpp(tmp_path / "factory.vpp", extra_classes=[("ProductX", "interface", None),
                                                              ("ConcreteProductX", "class", None)])
    _apply(path, "factory_method", {"product": "ProductX", "concrete_products": ["ConcreteProductX"],
                                    "creator": "CreatorX", "factory_method": "makeX"})
    creator = _class_info(path, "CreatorX")
    assert creator["kind"] == "abstract class"
    ops = {o["text"]: o for o in creator["operations"]}
    assert ops["+makeX() : ProductX"]["abstract"] is True


def test_abstract_factory_validates_dict_inputs(tmp_path):
    path = _make_vpp(tmp_path / "abstract_factory_err.vpp")
    ed = Editor(path, author="tester", seed=2)
    try:
        bad_params = [
            {"factory": "F", "products": "bad", "families": []},
            {"factory": "F", "products": [{}], "families": []},
            {"factory": "F", "products": [{"name": "TargetInterface"}], "families": []},
            {"factory": "F", "products": [{"name": "TargetInterface"}], "families": ["bad"]},
            {"factory": "F", "products": [{"name": "TargetInterface"}],
             "families": [{"name": "Fam", "products": []}]},
            {"factory": "F", "products": [{"name": "TargetInterface"}],
             "families": [{"name": "Fam", "products": {"Missing": "Concrete"}}]},
        ]
        for params in bad_params:
            with pytest.raises(VppError):
                apply_pattern(ed, "abstract_factory", params)
    finally:
        ed.close()
    assert verify(path) == []


def test_pattern_registry_aliases_and_descriptions():
    for key in ("adapter", "facade", "decorator", "composite"):
        assert key in PATTERNS
        info = describe_patterns()[key]
        assert "fragment_diagram" in info["parametry"]
        assert "language" in info["parametry"]
    assert pattern_key("fasada") == "facade"
    assert pattern_key("dekorator") == "decorator"
    assert pattern_key("kompozyt") == "composite"
    assert pattern_key("adapter") == "adapter"
    assert pattern_key("factory_method") == "factory_method"
    assert "factory_method" not in ALIASES
    with pytest.raises(VppError) as e:
        pattern_key("most")
    assert "Nieznany wzorzec" in str(e.value)


def test_server_apply_structural_pattern_and_list_patterns(tmp_path):
    path = _make_vpp(tmp_path / "server.vpp")
    out = str(tmp_path / "server-out.vpp")
    res = server.vpp_apply_pattern(path, out, "facade", {"facade": "Fasada", "subsystems": ["SubsystemA"]})
    assert res.startswith("Zapisano"), res
    assert verify(out) == []
    listed = json.loads(server.vpp_list_patterns())
    assert {"adapter", "facade", "decorator", "composite"} <= set(listed)
    assert "strukturalne" in server.PATTERN_DOC
