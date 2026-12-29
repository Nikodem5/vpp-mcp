import json
import shutil
import sqlite3
from pathlib import Path

from vpp_mcp import server
from vpp_mcp.edit import Editor
from vpp_mcp.notation import Obj, Raw, dump, parse, ref
from vpp_mcp.sequence import build_sequence_diagrams


def _copy(src, dst):
    shutil.copyfile(src, dst)
    return str(dst)


def _edit(path, fn, seed=1):
    ed = Editor(path, author="test", seed=seed)
    try:
        fn(ed)
        ed.commit()
    finally:
        ed.close()


def _rename_class(path, old, new):
    """Rename a class the way a VP rename is stored: row NAME and definition header."""
    c = sqlite3.connect(path)
    try:
        rows = c.execute(
            "select ID, DEFINITION from MODEL_ELEMENT where MODEL_TYPE='Class' and NAME=?", (old,)
        ).fetchall()
        assert len(rows) == 1
        rid, raw = rows[0]
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        old_head = f'{rid}:"{old}":Class'
        assert old_head in text
        text = text.replace(old_head, f'{rid}:"{new}":Class', 1)
        c.execute("update MODEL_ELEMENT set NAME=?, DEFINITION=? where ID=?",
                  (new, text.encode("utf-8"), rid))
        c.commit()
    finally:
        c.close()


def _insert_class_row(path, class_id, name):
    c = sqlite3.connect(path)
    try:
        obj = Obj(class_id, name, "Class", [])
        c.execute("insert into MODEL_ELEMENT (ID, MODEL_TYPE, NAME, DEFINITION) values (?,?,?,?)",
                  (class_id, "Class", name, dump(obj).encode("utf-8")))
        c.commit()
    finally:
        c.close()


def _rename_class_by_id(path, rid, old, new):
    c = sqlite3.connect(path)
    try:
        raw = c.execute("select DEFINITION from MODEL_ELEMENT where ID=?", (rid,)).fetchone()[0]
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        old_head = f'{rid}:"{old}":Class'
        assert old_head in text
        text = text.replace(old_head, f'{rid}:"{new}":Class', 1)
        c.execute("update MODEL_ELEMENT set NAME=?, DEFINITION=? where ID=?",
                  (new, text.encode("utf-8"), rid))
        c.commit()
    finally:
        c.close()


def _rename_class_and_constructor(path, old, new):
    c = sqlite3.connect(path)
    try:
        rows = c.execute(
            "select ID, DEFINITION from MODEL_ELEMENT where MODEL_TYPE='Class' and NAME=?", (old,)
        ).fetchall()
        assert len(rows) == 1
        rid, raw = rows[0]
        text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw
        obj = parse(text)
        obj.name, obj.name_raw = new, None
        for child in obj.children():
            if child.type == "Operation" and child.name == old:
                child.name, child.name_raw = new, None
        c.execute("update MODEL_ELEMENT set NAME=?, DEFINITION=? where ID=?",
                  (new, dump(obj).encode("utf-8"), rid))
        c.commit()
    finally:
        c.close()


def _add_use_case_association(path):
    c = sqlite3.connect(path)
    try:
        actor = Obj("ACT0000000000001", "CustomerActor", "Actor", [])
        uc = Obj("UC00000000000001", "PlaceOrder", "UseCase", [])
        end_a = Obj("END0000000000001", None, "AssociationEnd",
                    [("type", ref(actor.id)), ("EndModelElement", ref(actor.id)),
                     ("Direction", Raw("0"))], "NULL")
        end_u = Obj("END0000000000002", None, "AssociationEnd",
                    [("type", ref(uc.id)), ("EndModelElement", ref(uc.id)),
                     ("Direction", Raw("1"))], "NULL")
        assoc = Obj("REL0000000000001", None, "Association",
                    [("from", end_a), ("to", end_u)], "NULL")
        for obj, mtype, name in ((actor, "Actor", "CustomerActor"),
                                 (uc, "UseCase", "PlaceOrder"),
                                 (assoc, "Association", None)):
            c.execute("insert into MODEL_ELEMENT (ID, MODEL_TYPE, NAME, DEFINITION) values (?,?,?,?)",
                      (obj.id, mtype, name, dump(obj).encode("utf-8")))
        c.commit()
    finally:
        c.close()


def test_identical_self_and_copy(synthetic_vpp, tmp_path):
    copy = _copy(synthetic_vpp, tmp_path / "copy.vpp")
    expected = {
        "identical": True,
        "classes": {"added": [], "removed": [], "renamed": [], "changed": []},
        "relationships": {"added": [], "removed": []},
    }
    for a, b in ((synthetic_vpp, synthetic_vpp), (synthetic_vpp, copy)):
        data = json.loads(server.vpp_compare(a, b))
        assert data == expected


def test_delete_and_recreate_same_name_is_changed(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")
    _edit(before, lambda ed: ed.add_class("Widget", "class", attributes=["-a : int"]), seed=1)
    _edit(after, lambda ed: ed.add_class("Widget", "class", attributes=["-a : int", "-b : int"]), seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["added"] == []
    assert data["classes"]["removed"] == []
    assert data["classes"]["renamed"] == []
    assert data["classes"]["changed"] == [
        {"name": "Widget", "attributes": {"added": ["-b : int"], "removed": []}},
    ]


def test_rename_mentions_in_members_and_relationships_are_not_changes(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    _edit(before, lambda ed: ed.add_operation("Order", "+route(gateway : Gateway) : void"), seed=1)
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class(after, "Gateway", "PaymentGateway")
    data = json.loads(server.vpp_compare(before, after))
    assert data["identical"] is False
    assert data["classes"]["renamed"] == [{"from": "Gateway", "to": "PaymentGateway"}]
    assert data["classes"]["changed"] == []
    assert data["classes"]["added"] == []
    assert data["classes"]["removed"] == []
    assert data["relationships"] == {"added": [], "removed": []}


def test_renamed_also_changed_is_reported_under_new_name(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class(after, "Gateway", "PaymentGateway")
    _edit(after, lambda ed: ed.add_attribute("PaymentGateway", "-timeout : int"), seed=1)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "Gateway", "to": "PaymentGateway"}]
    assert data["classes"]["changed"] == [
        {"name": "PaymentGateway", "attributes": {"added": ["-timeout : int"], "removed": []}},
    ]
    assert data["relationships"] == {"added": [], "removed": []}


def test_changed_members_and_stereotypes_only_report_differing_fields(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")

    def prep(ed):
        ed.set_stereotype("Order", ["Old", "Keep"])

    _edit(before, prep, seed=1)
    after = _copy(before, tmp_path / "after.vpp")

    def modify(ed):
        ed.set_stereotype("Order", ["Keep", "New"])
        ed.change_attribute("Order", "note", "-note : String")
        ed.add_attribute("Order", "-tag : String", static=True)
        ed.add_operation("Order", "+close() : void", abstract=True)
        ed.remove_member("OrderItem", "subtotal")

    _edit(after, modify, seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["changed"] == [
        {
            "name": "Order",
            "stereotypes": {"added": ["New"], "removed": ["Old"]},
            "attributes": {"added": ["-note : String", "-tag : String {static}"],
                           "removed": ["-note : String [0..1]"]},
            "operations": {"added": ["+close() : void {abstract}"], "removed": []},
        },
        {
            "name": "OrderItem",
            "operations": {"added": [], "removed": ["+subtotal() : double"]},
        },
    ]


def test_kind_change_is_reported(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")
    _edit(before, lambda ed: ed.add_class("Shape", "class"), seed=1)
    _edit(after, lambda ed: ed.add_class("Shape", "abstract class"), seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["added"] == []
    assert data["classes"]["removed"] == []
    assert data["classes"]["changed"] == [
        {"name": "Shape", "kind": {"from": "class", "to": "abstract class"}},
    ]


def test_literals_added_and_removed(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")
    _edit(before, lambda ed: ed.add_class("Status", "enumeration", literals=["A", "B"]), seed=1)
    _edit(after, lambda ed: ed.add_class("Status", "enumeration", literals=["B", "C"]), seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["added"] == []
    assert data["classes"]["removed"] == []
    assert data["classes"]["changed"] == [
        {"name": "Status", "literals": {"added": ["C"], "removed": ["A"]}},
    ]


def test_member_order_does_not_matter(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")

    def reorder(ed):
        ed.remove_member("OrderItem", "quantity")
        ed.add_attribute("OrderItem", "-quantity : int")

    _edit(after, reorder, seed=1)
    data = json.loads(server.vpp_compare(before, after))
    assert data["identical"] is True
    assert data["classes"]["changed"] == []


def test_added_and_removed_classes_list_only_name_and_kind(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    _edit(before, lambda ed: ed.add_class("Legacy", "interface",
                                          operations=["+run() : void"]), seed=1)
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")
    _edit(after, lambda ed: ed.add_class("Builder", "class",
                                         attributes=["-ready : boolean"]), seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["added"] == [{"name": "Builder", "kind": "class"}]
    assert data["classes"]["removed"] == [{"name": "Legacy", "kind": "interface"}]
    assert set(data["classes"]["added"][0]) == {"name", "kind"}
    assert set(data["classes"]["removed"][0]) == {"name", "kind"}


def test_relationships_compared_by_kind_and_text_not_id(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")

    def add(ed):
        ed.add_relationship("dependency", "Order", "OrderItem", stereotype="use")

    _edit(before, add, seed=1)
    _edit(after, add, seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["identical"] is True


def test_relationships_added_removed_and_duplicate_counts(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")

    def prep_before(ed):
        ed.add_relationship("dependency", "Order", "OrderItem", stereotype="use")
        ed.add_relationship("dependency", "Order", "OrderItem", stereotype="use")
        ed.add_relationship("association", "Customer", "Gateway",
                            target_multiplicity="0..*", target_role="gateways")

    def prep_after(ed):
        ed.add_relationship("dependency", "Order", "OrderItem", stereotype="use")
        ed.add_relationship("association", "OrderItem", "Gateway",
                            target_multiplicity="1", target_role="items")

    _edit(before, prep_before, seed=1)
    _edit(after, prep_after, seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["relationships"]["added"] == [
        {"kind": "association", "text": 'OrderItem "" -- "1 items" Gateway'},
    ]
    assert data["relationships"]["removed"] == [
        {"kind": "association", "text": 'Customer "" -- "0..* gateways" Gateway'},
        {"kind": "dependency", "text": "Order ..> OrderItem «use»"},
    ]


def test_use_case_associations_are_left_out(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")
    _add_use_case_association(after)
    data = json.loads(server.vpp_compare(before, after))
    assert data["identical"] is True
    assert data["relationships"] == {"added": [], "removed": []}


def test_layout_diagrams_and_sequence_diagrams_are_not_reported(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")

    def changes(ed):
        ed.move_class("Order", 900, 700)
        ed.add_class_diagram("Extra")
        ed.add_to_diagram("Extra", ["Order", "OrderItem"], route=False)
        build_sequence_diagrams(ed, [{
            "name": "SD03 Extra",
            "participants": [{"actor": "Customer"}, {"name": "order", "class": "Order"}],
            "items": [{"type": "call", "from": "Customer", "to": "order", "operation": "total()"}],
        }])

    _edit(after, changes, seed=1)
    data = json.loads(server.vpp_compare(before, after))
    assert data["identical"] is True
    assert data["classes"]["changed"] == []
    assert data["relationships"] == {"added": [], "removed": []}


def test_names_in_added_and_removed_texts_come_from_their_own_files(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")

    def prep(ed):
        ed.add_attribute("Order", "-oldGw : Gateway")
        ed.add_relationship("dependency", "OrderItem", "Gateway", stereotype="use")

    _edit(before, prep, seed=1)
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class(after, "Gateway", "PaymentGateway")

    def modify(ed):
        ed.remove_member("Order", "oldGw")
        ed.add_attribute("Order", "-newGw : PaymentGateway")
        rel_id = next(r["id"] for r in ed.p.relationships()
                      if r["kind"] == "dependency" and r["from"] == "OrderItem"
                      and r["to"] == "PaymentGateway" and r["stereotype"] == "use")
        ed.remove_relationship(rel_id)
        ed.add_relationship("dependency", "OrderItem", "PaymentGateway", stereotype="create")

    _edit(after, modify, seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "Gateway", "to": "PaymentGateway"}]
    assert data["classes"]["changed"] == [
        {"name": "Order", "attributes": {
            "added": ["-newGw : PaymentGateway"],
            "removed": ["-oldGw : Gateway"],
        }},
    ]
    assert data["relationships"]["added"] == [
        {"kind": "dependency", "text": "OrderItem ..> PaymentGateway «create»"},
    ]
    assert data["relationships"]["removed"] == [
        {"kind": "dependency", "text": "OrderItem ..> Gateway «use»"},
    ]


def test_lists_are_sorted_and_output_is_deterministic(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")

    def changes(ed):
        ed.add_class("Zebra", "class")
        ed.add_class("Alpha", "interface")
        ed.add_class("Middle", "abstract class")
        ed.add_operation("Order", "+zeta() : void")
        ed.add_operation("Order", "+alpha() : void")
        ed.add_attribute("Order", "-z : int")
        ed.add_attribute("Order", "-a : int")
        ed.add_relationship("dependency", "Alpha", "Zebra", stereotype="use")
        ed.add_relationship("association", "Alpha", "Middle", target_role="m")
        ed.add_relationship("generalization", "Middle", "Zebra")

    _edit(after, changes, seed=1)
    raw1 = server.vpp_compare(before, after)
    raw2 = server.vpp_compare(before, after)
    assert raw1 == raw2
    data = json.loads(raw1)
    assert [c["name"] for c in data["classes"]["added"]] == ["Alpha", "Middle", "Zebra"]
    order = next(c for c in data["classes"]["changed"] if c["name"] == "Order")
    assert order["attributes"]["added"] == ["-a : int", "-z : int"]
    assert order["operations"]["added"] == ["+alpha() : void", "+zeta() : void"]
    rels = data["relationships"]["added"]
    assert rels == sorted(rels, key=lambda r: (r["kind"], r["text"]))
    assert len(rels) == 3


def test_rename_with_class_sharing_datatype_name_only_reports_rename(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    _edit(before, lambda ed: ed.add_class("double", "class", operations=["+value() : double"]), seed=1)
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class(after, "double", "Amount")
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "double", "to": "Amount"}]
    assert data["classes"]["changed"] == []
    assert data["classes"]["added"] == []
    assert data["classes"]["removed"] == []
    assert data["relationships"] == {"added": [], "removed": []}


def test_rename_with_duplicate_class_name_only_reports_rename(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    _edit(before, lambda ed: ed.add_attribute("Order", "-gw : Gateway"), seed=1)
    _insert_class_row(before, "DUPGATEWAY000002", "Gateway")
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class_by_id(after, "DUPGATEWAY000002", "Gateway", "LegacyGateway")
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "Gateway", "to": "LegacyGateway"}]
    assert data["classes"]["changed"] == []
    assert data["classes"]["added"] == []
    assert data["classes"]["removed"] == []
    assert data["relationships"] == {"added": [], "removed": []}


def test_rename_to_deleted_class_name_keeps_removed_raw_names(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")

    def prep(ed):
        ed.add_class("Alpha", "class")
        ed.add_class("Beta", "class")
        ed.add_operation("Order", "+handle(x : Alpha) : void")
        ed.add_operation("Order", "+handle(x : Beta) : void")
        ed.add_relationship("dependency", "Order", "Alpha", stereotype="use")
        ed.add_relationship("dependency", "Order", "Beta", stereotype="use")

    _edit(before, prep, seed=1)
    after = _copy(before, tmp_path / "after.vpp")
    ed = Editor(after, author="test", seed=2)
    try:
        beta = ed.p.find_class("Beta")
        beta_id = beta.id
        order = ed.p.find_class("Order")
        target = None
        for member in order.obj.children():
            if member.type != "Operation" or member.name != "handle":
                continue
            params = [c for c in member.children() if c.type == "Parameter"]
            if params and isinstance(params[0].get("type"), Raw) and params[0].get("type").text == f"<{beta_id}>":
                target = member
        assert target is not None
        order.obj.get("Child").items.remove(target)
        ed.touch(order)
        rel_id = next(r["id"] for r in ed.p.relationships()
                      if r["kind"] == "dependency" and r["from"] == "Order"
                      and r["to"] == "Beta" and r["stereotype"] == "use")
        ed.remove_relationship(rel_id)
        ed.commit()
    finally:
        ed.close()
    c = sqlite3.connect(after)
    c.execute("delete from MODEL_ELEMENT where ID=?", (beta_id,))
    c.commit()
    c.close()
    _rename_class(after, "Alpha", "Beta")
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "Alpha", "to": "Beta"}]
    assert data["classes"]["removed"] == [{"name": "Beta", "kind": "class"}]
    assert data["classes"]["added"] == []
    assert data["classes"]["changed"] == [
        {"name": "Order", "operations": {"added": [], "removed": ["+handle(x : Beta) : void"]}},
    ]
    assert data["relationships"]["added"] == []
    assert data["relationships"]["removed"] == [
        {"kind": "dependency", "text": "Order ..> Beta «use»"},
    ]


def test_renamed_class_constructor_is_not_a_change(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    _edit(before, lambda ed: ed.add_class("LegacyThing", "class",
                                          operations=["+LegacyThing(x : int)"]), seed=1)
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class_and_constructor(after, "LegacyThing", "NewThing")
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "LegacyThing", "to": "NewThing"}]
    assert data["classes"]["changed"] == []
    assert data["relationships"] == {"added": [], "removed": []}


def test_rename_inside_generic_type_is_not_a_change(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    _edit(before, lambda ed: ed.add_attribute("Order", "-gws : List<Gateway>"), seed=1)
    after = _copy(before, tmp_path / "after.vpp")
    _rename_class(after, "Gateway", "PaymentGateway")
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["renamed"] == [{"from": "Gateway", "to": "PaymentGateway"}]
    assert data["classes"]["changed"] == []
    assert data["relationships"] == {"added": [], "removed": []}


def test_relationships_of_added_and_removed_classes_are_listed(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")

    def prep_before(ed):
        ed.add_class("OldNode", "class")
        ed.add_relationship("dependency", "OldNode", "Order", stereotype="use")
        ed.add_relationship("generalization", "OldNode", "OrderItem")

    _edit(before, prep_before, seed=1)
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")

    def prep_after(ed):
        ed.add_class("NewNode", "class")
        ed.add_relationship("dependency", "Order", "NewNode", stereotype="create")
        ed.add_relationship("association", "NewNode", "OrderItem",
                            target_multiplicity="1", target_role="items")

    _edit(after, prep_after, seed=2)
    data = json.loads(server.vpp_compare(before, after))
    assert data["classes"]["added"] == [{"name": "NewNode", "kind": "class"}]
    assert data["classes"]["removed"] == [{"name": "OldNode", "kind": "class"}]
    assert data["classes"]["changed"] == []
    assert data["relationships"]["added"] == [
        {"kind": "association", "text": 'NewNode "" -- "1 items" OrderItem'},
        {"kind": "dependency", "text": "Order ..> NewNode «create»"},
    ]
    assert data["relationships"]["removed"] == [
        {"kind": "dependency", "text": "OldNode ..> Order «use»"},
        {"kind": "generalization", "text": "OldNode --|> OrderItem"},
    ]


def test_errors_start_with_blad_and_files_are_not_changed(synthetic_vpp, tmp_path):
    before = _copy(synthetic_vpp, tmp_path / "before.vpp")
    after = _copy(synthetic_vpp, tmp_path / "after.vpp")
    before_bytes = Path(before).read_bytes()
    after_bytes = Path(after).read_bytes()
    server.vpp_compare(before, after)
    assert Path(before).read_bytes() == before_bytes
    assert Path(after).read_bytes() == after_bytes

    missing = str(tmp_path / "missing.vpp")
    txt = tmp_path / "plain.txt"
    txt.write_bytes(b"x")
    for a, b in ((missing, after), (before, missing), (str(txt), after), (before, str(txt))):
        result = server.vpp_compare(a, b)
        assert result.startswith("BŁĄD:")
