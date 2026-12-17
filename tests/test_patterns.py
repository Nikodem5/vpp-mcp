"""Tests of stereotypes, class diagrams and design patterns.

Run by default against the synthetic fixture built in ``tests/conftest.py``.  The optional
``@pytest.mark.sample`` test runs against any project supplied through ``VPP_SAMPLE``.
"""
import json
import os
import shutil

import pytest

from vpp_mcp import server as S
from vpp_mcp.project import Project
from vpp_mcp.verify import verify


def out_of(tmp_path, name="out.vpp"):
    return str(tmp_path / name)


def ok(result: str, out: str):
    assert not result.startswith("BŁĄD"), result
    assert verify(out) == [], verify(out)


def test_unknown_field_is_an_error(fixture_vpp, tmp_path):
    r = S.vpp_edit_class_model(fixture_vpp, out_of(tmp_path), [{"op": "add_class", "name": "X", "stereotyp": "A"}])
    assert r.startswith("BŁĄD") and "nieznane pola" in r


def test_stereotypes_and_fragment_diagram(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_edit_class_model(fixture_vpp, out, [
        {"op": "add_class", "name": "TestA", "kind": "interface", "stereotypes": ["Rola"], "operations": ["+f() : void"], "near": "Order"},
        {"op": "set_stereotype", "class": "Order", "stereotypes": ["Produkt"]},
        {"op": "add_class_diagram", "name": "Fragment"},
        {"op": "add_to_diagram", "diagram": "Fragment", "classes": ["Order", "Customer", "OrderItem", "TestA"]},
    ])
    ok(r, out)
    p = Project(out)
    try:
        assert p.user_stereotypes(p.find_class("Order")) == ["Produkt"]
        assert p.user_stereotypes(p.find_class("TestA")) == ["Rola"]
        frag = p.find_diagram("Fragment")
        names = {p.me[s.model].name for s in p.shapes_on(frag.id) if s.model_type == "Class"}
        assert names == {"Order", "Customer", "OrderItem", "TestA"}
        assert any(s.model_type == "Association" for s in p.shapes_on(frag.id))     # Customer -- Order
    finally:
        p.close()
    # the main diagram is still the default one for later edits
    assert S.vpp_edit_class_model(out, out, [{"op": "add_class", "name": "TestB"}], overwrite_output=True).startswith("Zapisano")
    # clearing
    r = S.vpp_edit_class_model(out, out, [{"op": "set_stereotype", "class": "Order", "stereotypes": []}], overwrite_output=True)
    ok(r, out)


def test_singleton(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_apply_pattern(fixture_vpp, out, "singleton", {
        "class": "OnlineGateway", "drop_parameters": True,
        "fragment_diagram": "Singleton: after", "fragment_context": ["Order", "OrderItem"],
    })
    ok(r, out)
    c = json.loads(S.vpp_get_class(out, "OnlineGateway"))
    assert c["stereotypes"] == ["Singleton"]
    assert "-instance : OnlineGateway" in [a["text"] for a in c["attributes"]]
    ops = {o["text"]: o for o in c["operations"]}
    assert "-OnlineGateway()" in ops and ops["+getInstance() : OnlineGateway"]["static"]
    order = json.loads(S.vpp_get_class(out, "Order"))
    assert not any("OnlineGateway" in o["text"] for o in order["operations"])
    assert any(o["text"] == "+processPayment() : void" for o in order["operations"])
    assert S.vpp_edit_class_model(out, out, [], overwrite_output=True).startswith("Zapisano")


def test_builder(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_apply_pattern(fixture_vpp, out, "builder", {
        "product": "Order", "builder": "OrderBuilder", "concrete_builder": "CustomerOrderBuilder",
        "director": "OrderDirector", "language": "en",
        "steps": ["+addItemFromCart(item : OrderItem) : void", "+setNote(note : String) : void"],
        "concrete_constructor": ["customer : Customer"],
        "product_constructor": "+Order(customer : Customer)",
        "product_operations": ["+addLine(item : OrderItem) : void"],
        "clients": ["Customer"], "fragment_diagram": "Builder: after", "fragment_context": ["OrderItem"],
    })
    ok(r, out)
    p = Project(out)
    try:
        rel = {x["text"] for x in p.relationships()}
        assert "CustomerOrderBuilder ..|> OrderBuilder" in rel
        assert "CustomerOrderBuilder ..> Order «create»" in rel
        assert "Customer ..> OrderDirector «create»" in rel
        assert p.user_stereotypes(p.find_class("OrderDirector")) == ["Director"]
        z = p.member_lines(p.find_class("Order"))["operations"]
        assert any(o["text"] == "+Order(customer : Customer)" and o["constructor"] for o in z)
        assert any(o["text"] == "+addLine(item : OrderItem) : void" for o in z)
    finally:
        p.close()


def test_factory_method(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_apply_pattern(fixture_vpp, out, "factory_method", {
        "product": "Gateway", "concrete_products": ["OnlineGateway"],
        "creator": "GatewayFactory", "factory_method": "createGateway",
        "concrete_creators": ["OnlineGatewayFactory"], "language": "en",
    })
    ok(r, out)
    p = Project(out)
    try:
        rel = {x["text"] for x in p.relationships()}
        assert "OnlineGatewayFactory --|> GatewayFactory" in rel
        assert "OnlineGatewayFactory ..> OnlineGateway «create»" in rel
        assert "GatewayFactory ..> Gateway «use»" in rel
        assert p.kind_of(p.find_class("GatewayFactory")) == "abstract class"
        assert p.user_stereotypes(p.find_class("Gateway")) == ["Product"]
        ops = p.member_lines(p.find_class("GatewayFactory"))["operations"]
        assert any(o["text"].startswith("+createGateway()") and o["abstract"] for o in ops)
    finally:
        p.close()


def test_abstract_factory(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_apply_pattern(fixture_vpp, out, "abstract_factory", {
        "factory": "PaymentFactory",
        "products": [{"name": "Gateway", "method": "createGateway"}],
        "families": [
            {"name": "OnlineFactory", "products": {"Gateway": "OnlineGateway"}},
            {"name": "PremiumFactory", "products": {"Gateway": "PremiumGateway"}},
        ],
        "clients": ["Order"],
    })
    ok(r, out)
    p = Project(out)
    try:
        rel = {x["text"] for x in p.relationships()}
        assert "OnlineFactory ..|> PaymentFactory" in rel
        assert "PremiumFactory ..|> PaymentFactory" in rel
        assert "OnlineFactory ..> OnlineGateway «create»" in rel
        assert "PremiumFactory ..> PremiumGateway «create»" in rel
        assert "Order ..> PaymentFactory «use»" in rel
        assert p.kind_of(p.find_class("PaymentFactory")) == "interface"
    finally:
        p.close()


def test_prototype(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_apply_pattern(fixture_vpp, out, "prototype", {"class": "Order", "clients": ["Customer"], "language": "en"})
    ok(r, out)
    p = Project(out)
    try:
        rel = {x["text"] for x in p.relationships()}
        assert "Order ..|> Prototyp" in rel
        assert "Customer ..> Prototyp «use»" in rel
        assert p.kind_of(p.find_class("Prototyp")) == "interface"
        ops = p.member_lines(p.find_class("Order"))["operations"]
        assert any(o["text"] == "+klonuj() : Order" for o in ops)
        assert p.user_stereotypes(p.find_class("Order")) == ["ConcretePrototype"]
    finally:
        p.close()


def test_pattern_errors(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    assert "nieznane parametry" in S.vpp_apply_pattern(fixture_vpp, out, "singleton", {"class": "Customer", "zly": 1})
    assert "Nieznany wzorzec" in S.vpp_apply_pattern(fixture_vpp, out, "most", {})
    assert not os.path.exists(out)          # nothing is written on error
    assert "Singleton" in S.vpp_list_patterns()


def test_auto_layout_fragment(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_edit_class_model(fixture_vpp, out, [
        {"op": "add_class_diagram", "name": "Fragment"},
        {"op": "add_to_diagram", "diagram": "Fragment", "classes": ["Customer", "Order", "OrderItem", "Gateway"]},
        {"op": "auto_layout", "diagram": "Fragment"}])
    ok(r, out)
    assert "Po: nakładania 0, linie_przez_klasy 0, przecięcia_linii 0" in r


def test_auto_route_writes_bends_and_label_rectangles(fixture_vpp, tmp_path):
    out = out_of(tmp_path)
    r = S.vpp_edit_class_model(fixture_vpp, out, [
        {"op": "add_class_diagram", "name": "Fragment"},
        {"op": "add_to_diagram", "diagram": "Fragment", "classes": ["Customer", "Order", "OrderItem"]},
        {"op": "auto_layout", "diagram": "Fragment", "route": False},
        {"op": "auto_route", "diagram": "Fragment"}])
    ok(r, out)
    assert "ortogonalnie" in r
    p = Project(out)
    try:
        d = p.find_diagram("Fragment", "ClassDiagram")
        conns = [s for s in p.shapes_on(d.id) if s.model_type == "Association"]
        assert conns
        for s in conns:
            assert s.obj.text("connectorStyle") == "0"
            pts = [tuple(int(v) for v in q.split(",")) for q in s.obj.text("_points").strip('"').split(";") if q]
            assert len(pts) >= 2
            assert s.obj.get("multiplicityBRectangle") is not None
    finally:
        p.close()


@pytest.mark.sample
def test_sample_project_compatibility(sample_vpp, tmp_path):
    """Apply an edit and a diagram fragment to any real project supplied via VPP_SAMPLE."""
    src = tmp_path / "src.vpp"
    shutil.copyfile(sample_vpp, src)
    p = Project(str(src))
    try:
        classes = [r for r in p.classifiers() if p.kind_of(r) == "class"]
        if not classes or not p.class_diagrams():
            pytest.skip("sample has no class diagram with a class")
        existing = {r.name for r in p.me.values()} | {d.name for d in p.dg.values()}
    finally:
        p.close()
    name = "TrackDProbe"
    while name in existing:
        name += "X"
    out = tmp_path / "out.vpp"
    r = S.vpp_edit_class_model(str(src), str(out), [
        {"op": "add_class", "name": name, "kind": "interface", "operations": ["+probe() : void"], "near": classes[0].name},
        {"op": "add_class_diagram", "name": "Track D probe"},
        {"op": "add_to_diagram", "diagram": "Track D probe", "classes": [name, classes[0].name]},
    ])
    assert not r.startswith("BŁĄD"), r
    p = Project(str(out))
    try:
        assert p.find_class(name).name == name
        d = p.find_diagram("Track D probe")
        names = {p.me[s.model].name for s in p.shapes_on(d.id) if s.model_type == "Class"}
        assert names == {name, classes[0].name}
    finally:
        p.close()
