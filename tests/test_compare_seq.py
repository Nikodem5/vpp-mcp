"""Comparison of the sequence diagrams of two .vpp files."""
import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from vpp_mcp import server
from vpp_mcp.compare_seq import compare_sequence_files
from vpp_mcp.edit import Editor
from vpp_mcp.notation import Lst, Obj, Raw, dump, parse, ref
from vpp_mcp.project import Project, VppError, ref_id, ref_in_frame
from vpp_mcp.sequence import build_sequence_diagrams, delete_sequence_diagram

NOTHING = {"added": [], "removed": [], "renamed": [], "changed": []}
IDENTICAL = {"identical": True, "diagrams": NOTHING}

CUSTOMER = {"actor": "Customer"}
ORDER = {"name": "order", "class": "Order"}
ITEM = {"name": "item", "class": "OrderItem"}
GATEWAY = {"name": "gateway", "class": "OnlineGateway"}

PLACE = "SD01 Place order"
PAY = "SD02 Pay order"


# ------------------------------------------------------------------ building files
def _edit(path, fn, seed=1):
    ed = Editor(path, author="test", seed=seed)
    try:
        fn(ed)
        ed.commit()
    finally:
        ed.close()


def _copy(src, dst):
    shutil.copyfile(src, dst)
    return str(dst)


def _build(path, *specs, seed=1):
    _edit(path, lambda ed: build_sequence_diagrams(ed, list(specs)), seed)


def _sd(name, participants, items, **more):
    return dict(name=name, participants=participants, items=items, **more)


def _signal(label, frm="Customer", to="order"):
    return {"type": "signal", "from": frm, "to": to, "label": label}


def _call(op, frm="Customer", to="order"):
    return {"type": "call", "from": frm, "to": to, "operation": op}


def _return(label, frm="order", to="Customer"):
    return {"type": "return", "from": frm, "to": to, "label": label}


@pytest.fixture
def files(synthetic_vpp, tmp_path):
    """(before, after): two copies of the same project."""
    return _copy(synthetic_vpp, tmp_path / "before.vpp"), _copy(synthetic_vpp, tmp_path / "after.vpp")


@pytest.fixture
def pair(synthetic_vpp, tmp_path):
    """Both files get the diagrams built by ``*specs``, with the same IDs."""
    def make(*specs, prepare=None):
        before = _copy(synthetic_vpp, tmp_path / "before.vpp")
        if prepare:
            _edit(before, prepare, seed=5)
        _build(before, *specs, seed=1)
        return before, _copy(before, tmp_path / "after.vpp")
    return make


@pytest.fixture
def rebuilt(synthetic_vpp, tmp_path):
    """A diagram of the same name built separately (other IDs) in each file."""
    def make(spec_before, spec_after):
        before = _copy(synthetic_vpp, tmp_path / "before.vpp")
        after = _copy(synthetic_vpp, tmp_path / "after.vpp")
        _build(before, spec_before, seed=1)
        _build(after, spec_after, seed=2)
        return before, after
    return make


@pytest.fixture
def flow_of(rebuilt):
    """All flow lines of a diagram, seen as additions to an empty diagram with the same participants."""
    def make(participants, items, change=None):
        before, after = rebuilt(_sd("T", participants, []), _sd("T", participants, items))
        if change:
            change(after)
        flow = _only_change(before, after)["flow"]
        assert all(line.startswith("+ ") for line in flow)
        return [line[2:] for line in flow]
    return make


# ------------------------------------------------------------------ editing stored rows, the way VP stores them
def _change(path, table, rid, fn):
    with closing(sqlite3.connect(path)) as c:
        raw = c.execute(f"select DEFINITION from {table} where ID=?", (rid,)).fetchone()[0]
        obj = parse(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
        fn(obj)
        c.execute(f"update {table} set DEFINITION=? where ID=?", (dump(obj).encode("utf-8"), rid))
        c.commit()


def _rename(path, table, rid, new):
    def header(obj):
        obj.name, obj.name_raw = new, None
    _change(path, table, rid, header)
    with closing(sqlite3.connect(path)) as c:
        c.execute(f"update {table} set NAME=? where ID=?", (new, rid))
        c.commit()


def _sql(path, statement, args=()):
    with closing(sqlite3.connect(path)) as c:
        c.execute(statement, args)
        c.commit()


def _set(**values):
    def fn(obj):
        for k, v in values.items():
            obj.set(k, Raw(str(v)))
    return fn


def _diagram_id(path, name):
    with closing(Project(path)) as p:
        return p.find_diagram(name, "InteractionDiagram").id


def _frame(p, name):
    return ref_id(p.find_diagram(name, "InteractionDiagram").obj.text("_rootFrame"))


def _rename_diagram(path, old, new):
    did = _diagram_id(path, old)
    _rename(path, "DIAGRAM", did, new)
    return did


def _rename_class(path, old, new, constructor=False):
    with closing(Project(path)) as p:
        rid = p.find_class(old).id
    _rename(path, "MODEL_ELEMENT", rid, new)
    if constructor:
        def fn(obj):
            for child in obj.children():
                if child.type == "Operation" and child.name == old:
                    child.name, child.name_raw = new, None
        _change(path, "MODEL_ELEMENT", rid, fn)
    return rid


def _element(path, diagram, mtype, name=None, **texts):
    """ID of the only element of a type (optionally with a name / key values) in a diagram's frame tree."""
    with closing(Project(path)) as p:
        frame = _frame(p, diagram)

        def inside(r):
            if r.model_type == "Message":
                return any(ref_in_frame(r.obj.get(k).text("EndModelElement") or "", frame) for k in ("from", "to"))
            while r is not None:
                if r.parent == frame:
                    return True
                r = p.me.get(r.parent)
            return False
        hits = [r.id for r in p.by_type(mtype) if inside(r) and (name is None or r.name == name)
                and all(r.obj.text(k) == v for k, v in texts.items())]
    assert len(hits) == 1, hits
    return hits[0]


def _shape(path, model_id):
    with closing(Project(path)) as p:
        hits = [s for s in p.de.values() if s.model == model_id]
        assert len(hits) == 1
        return hits[0]


def _operand(path, diagram, guard):
    with closing(Project(path)) as p:
        hits = [r.id for r in p.by_type("InteractionOperand") if r.obj.get("guard").text("constraint") == guard]
    assert len(hits) == 1
    return hits[0]


def _set_message_y(path, model_id, y):
    """Move a message arrow vertically: the first point is relative to the sender's shape."""
    sh = _shape(path, model_id)
    with closing(Project(path)) as p:
        origin = p.geometry(p.de[ref_id(sh.obj.text("_fromShape"))])[1]
    x = sh.obj.text("_points").split(",")[0]
    rest = sh.obj.text("_points").split(";", 1)[1]
    _change(path, "DIAGRAM_ELEMENT", sh.id, _set(_points=f'"{x},{y - origin};{rest}"'))


# ------------------------------------------------------------------ results
def _only_change(before, after, diagram=None):
    data = compare_sequence_files(before, after, diagram)
    assert data["identical"] is False
    assert {k: v for k, v in data["diagrams"].items() if k != "changed"} == {"added": [], "removed": [], "renamed": []}
    assert len(data["diagrams"]["changed"]) == 1, data
    return data["diagrams"]["changed"][0]


def _after_lines(before, after):
    """The flow of the after file, read from the diff."""
    return [line[2:] for line in _only_change(before, after)["flow"] if line[0] != "-"]


# ================================================================== R1: entry points
def test_same_file_and_copy_are_identical(synthetic_vpp, files):
    before, after = files
    assert compare_sequence_files(synthetic_vpp, synthetic_vpp) == IDENTICAL
    assert compare_sequence_files(before, after) == IDENTICAL
    assert json.loads(server.vpp_compare_sequence_diagrams(before, after)) == IDENTICAL


def test_files_without_sequence_diagrams_are_identical(files):
    for path in files:
        _edit(path, lambda ed: (delete_sequence_diagram(ed, PAY), delete_sequence_diagram(ed, PLACE)))
    assert compare_sequence_files(*files) == IDENTICAL


def test_tool_returns_the_comparison_as_json(files):
    before, after = files
    _rename_diagram(after, PLACE, "SD01 Złóż zamówienie")
    text = server.vpp_compare_sequence_diagrams(before, after)
    assert json.loads(text) == compare_sequence_files(before, after)
    assert "Złóż zamówienie" in text


def test_tool_is_registered_with_an_optional_diagram():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    tool = tools["vpp_compare_sequence_diagrams"]
    assert set(tool.inputSchema["properties"]) == {"path_before", "path_after", "diagram"}
    assert set(tool.inputSchema["required"]) == {"path_before", "path_after"}
    assert tool.description


def test_input_files_are_not_changed_and_are_released(files):
    before, after = files
    _rename_diagram(after, PLACE, "Other")
    contents = [Path(f).read_bytes() for f in files]
    folder = sorted(os.listdir(os.path.dirname(before)))
    compare_sequence_files(before, after)
    server.vpp_compare_sequence_diagrams(before, after, "NoSuch")
    assert [Path(f).read_bytes() for f in files] == contents
    assert sorted(os.listdir(os.path.dirname(before))) == folder
    for f in files:
        os.remove(f)                    # fails on Windows while a connection is open


def test_before_file_is_released_when_the_after_file_cannot_be_read(files, tmp_path):
    before, _ = files
    broken = tmp_path / "broken.vpp"
    broken.write_bytes(b"this is not a database" * 100)
    assert server.vpp_compare_sequence_diagrams(before, str(broken)).startswith("BŁĄD")
    os.remove(before)


def test_bad_paths_return_polish_errors(files, tmp_path):
    before, after = files
    missing = str(tmp_path / "missing.vpp")
    txt = tmp_path / "plain.txt"
    txt.write_bytes(b"x")
    for a, b in ((missing, after), (before, missing), (str(txt), after), (before, str(txt))):
        assert server.vpp_compare_sequence_diagrams(a, b).startswith("BŁĄD:")


# ================================================================== R2: matching
def test_added_and_removed_diagrams_are_sorted_names(files):
    before, after = files
    parts = [CUSTOMER, ORDER]
    _build(before, _sd("Z old", parts, [_signal("a")]), _sd("A old", parts, [_signal("a")]), seed=1)
    _build(after, _sd("Z new", parts, [_signal("a")]), _sd("A new", parts, [_signal("a")]), seed=2)
    assert compare_sequence_files(before, after) == {"identical": False, "diagrams": {
        "added": ["A new", "Z new"], "removed": ["A old", "Z old"], "renamed": [], "changed": []}}


def test_rename_in_place_is_reported_once_and_refs_to_it_are_not_changes(files):
    before, after = files
    _rename_diagram(after, PLACE, "SD01 Submit order")
    assert compare_sequence_files(before, after) == {"identical": False, "diagrams": {
        **NOTHING, "renamed": [{"from": PLACE, "to": "SD01 Submit order"}]}}


def test_renames_are_sorted_and_ids_win_over_names(files):
    before, after = files
    _rename_diagram(after, PLACE, "tmp")
    _rename_diagram(after, PAY, PLACE)
    _rename_diagram(after, "tmp", PAY)
    assert compare_sequence_files(before, after) == {"identical": False, "diagrams": {
        **NOTHING, "renamed": [{"from": PLACE, "to": PAY}, {"from": PAY, "to": PLACE}]}}


def test_recreated_diagram_with_the_same_name_is_matched_by_name(rebuilt):
    parts = [CUSTOMER, ORDER]
    before, after = rebuilt(_sd("T", parts, [_signal("a")]), _sd("T", parts, [_signal("a")]))
    assert _diagram_id(before, "T") != _diagram_id(after, "T")
    assert compare_sequence_files(before, after) == IDENTICAL


def test_recreated_diagram_reports_only_content_differences(rebuilt):
    parts = [CUSTOMER, ORDER]
    before, after = rebuilt(_sd("T", parts, [_signal("a")]), _sd("T", parts, [_signal("a"), _signal("b")]))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "  [signal] Customer -> order:Order: a",
        "+ [signal] Customer -> order:Order: b",
    ]}


def test_rename_into_the_name_of_a_deleted_diagram(pair):
    parts = [CUSTOMER, ORDER]
    before, after = pair(_sd("One", parts, [_signal("a")]), _sd("Two", parts, [_signal("b")]))
    _edit(after, lambda ed: delete_sequence_diagram(ed, "One"))
    _rename_diagram(after, "Two", "One")
    assert compare_sequence_files(before, after) == {"identical": False, "diagrams": {
        **NOTHING, "renamed": [{"from": "Two", "to": "One"}], "removed": ["One"]}}


@pytest.mark.parametrize("extra_in", ["before", "after"])
def test_duplicate_names_pair_in_id_order(files, extra_in):
    two, one = files if extra_in == "before" else files[::-1]
    parts = [CUSTOMER, ORDER]
    _build(two, _sd("X", parts, [_signal("x")]), _sd("Y", parts, [_signal("y")]), seed=1)
    first = min(("X", "Y"), key=lambda n: _diagram_id(two, n))
    label = first.lower()
    _rename_diagram(two, "X", "Dup")
    with closing(Project(two)) as p:
        other = next(d.id for d in p.dg.values() if d.name == "Y")
    _rename(two, "DIAGRAM", other, "Dup")
    _build(one, _sd("Dup", parts, [_signal(label)]), seed=2)
    key = "removed" if extra_in == "before" else "added"
    assert compare_sequence_files(*files) == {"identical": False, "diagrams": {**NOTHING, key: ["Dup"]}}


def test_renamed_and_modified_diagram_is_changed_under_its_new_name(pair):
    before, after = pair(_sd("Old", [CUSTOMER, ORDER], [_signal("a")]))
    _rename(after, "MODEL_ELEMENT", _element(after, "Old", "Message", "a"), "b")
    _rename_diagram(after, "Old", "New")
    data = compare_sequence_files(before, after)
    assert data == {"identical": False, "diagrams": {
        **NOTHING, "renamed": [{"from": "Old", "to": "New"}], "changed": [{"name": "New", "flow": [
            "- [signal] Customer -> order:Order: a",
            "+ [signal] Customer -> order:Order: b",
        ]}]}}


def test_changed_diagrams_are_sorted_by_name(files):
    before, after = files
    parts = [CUSTOMER, ORDER]
    names = ["Z", "A", "M"]
    _build(before, *[_sd(n, parts, []) for n in names], seed=1)
    _build(after, *[_sd(n, parts, [_signal("s")]) for n in names], seed=2)
    assert [c["name"] for c in compare_sequence_files(before, after)["diagrams"]["changed"]] == ["A", "M", "Z"]


# ================================================================== R3: diagram filter
@pytest.fixture
def renamed_and_changed(pair):
    parts = [CUSTOMER, ORDER]
    before, after = pair(_sd("One", parts, [_signal("a")]), _sd("Two", parts, [_signal("b")]))
    _rename_diagram(after, "One", "Uno")
    _rename(after, "MODEL_ELEMENT", _element(after, "Two", "Message", "b"), "c")
    return before, after


@pytest.mark.parametrize("name", ["One", "Uno"])
def test_filter_accepts_the_old_and_the_new_name(renamed_and_changed, name):
    assert compare_sequence_files(*renamed_and_changed, name) == {"identical": False, "diagrams": {
        **NOTHING, "renamed": [{"from": "One", "to": "Uno"}]}}


def test_filter_shows_changes_of_that_diagram_only(renamed_and_changed):
    before, after = renamed_and_changed
    expected = {"identical": False, "diagrams": {**NOTHING, "changed": [{"name": "Two", "flow": [
        "- [signal] Customer -> order:Order: b",
        "+ [signal] Customer -> order:Order: c",
    ]}]}}
    assert compare_sequence_files(before, after, "Two") == expected
    assert compare_sequence_files(before, after, diagram="Two") == expected
    assert json.loads(server.vpp_compare_sequence_diagrams(before, after, "Two")) == expected


def test_filter_on_an_unchanged_diagram_is_identical_despite_other_changes(renamed_and_changed):
    assert compare_sequence_files(*renamed_and_changed, PLACE) == IDENTICAL


def test_filtered_diagram_still_knows_that_its_ref_target_was_renamed(files):
    before, after = files
    _rename_diagram(after, PLACE, "SD01 Submit order")
    assert compare_sequence_files(before, after, PAY) == IDENTICAL


def test_filter_finds_a_diagram_present_in_one_file(files):
    before, after = files
    _build(after, _sd("SD03", [CUSTOMER, ORDER], [_signal("a")]), _sd("SD04", [CUSTOMER, ORDER], [_signal("a")]))
    assert compare_sequence_files(before, after, "SD03") == {
        "identical": False, "diagrams": {**NOTHING, "added": ["SD03"]}}
    assert compare_sequence_files(after, before, "SD03") == {
        "identical": False, "diagrams": {**NOTHING, "removed": ["SD03"]}}


def test_filter_with_an_unknown_name_lists_diagrams_of_both_files(files):
    before, after = files
    _build(before, _sd("Only before", [CUSTOMER, ORDER], [_signal("a")]), seed=1)
    _build(after, _sd("Only after", [CUSTOMER, ORDER], [_signal("a")]), seed=2)
    with pytest.raises(VppError) as e:
        compare_sequence_files(before, after, "NoSuch")
    for name in ("NoSuch", PLACE, PAY, "Only before", "Only after"):
        assert name in str(e.value)
    assert server.vpp_compare_sequence_diagrams(before, after, "NoSuch").startswith("BŁĄD:")


@pytest.mark.parametrize("name", ["CD", ""])
def test_filter_rejects_class_diagrams_and_an_empty_name(files, name):
    with pytest.raises(VppError):
        compare_sequence_files(*files, name)


# ================================================================== R4: participants
def test_participant_order_does_not_matter(rebuilt):
    items = [_signal("a")]
    before, after = rebuilt(_sd("T", [CUSTOMER, ORDER, ITEM], items), _sd("T", [ITEM, CUSTOMER, ORDER], items))
    assert compare_sequence_files(before, after) == IDENTICAL


def test_added_and_removed_participants_are_sorted(rebuilt):
    before, after = rebuilt(
        _sd("T", [CUSTOMER, ORDER, {"actor": "Clerk"}, ITEM], []),
        _sd("T", [CUSTOMER, {"name": "z", "class": "Order"}, {"name": "", "class": "Gateway"}, ITEM, {"actor": "Bank"}], []))
    assert _only_change(before, after) == {"name": "T", "participants": {
        "added": [":Gateway", "actor Bank", "z : Order"], "removed": ["actor Clerk", "order : Order"]}}


def test_renamed_lifeline_variable_is_a_change(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a")]))
    _rename(after, "MODEL_ELEMENT", _element(after, "T", "InteractionLifeLine"), "ord")
    assert _only_change(before, after) == {
        "name": "T",
        "participants": {"added": ["ord : Order"], "removed": ["order : Order"]},
        "flow": ["- [signal] Customer -> order:Order: a", "+ [signal] Customer -> ord:Order: a"],
    }


def test_class_rename_is_not_a_participant_or_message_change(pair):
    before, after = pair(_sd("T", [ORDER, {"name": "gateway", "class": "Gateway"}, {"name": "", "class": "Gateway"}], [
        {"type": "found", "to": "order", "operation": "processPayment(gateway)"},
        _call("pay(amount)", "order", "gateway"),
        _return("true", "gateway", "order"),
        _signal("ping", "order", ":Gateway"),
    ]))
    _rename_class(after, "Gateway", "PaymentGateway")
    assert compare_sequence_files(before, after) == IDENTICAL


def test_class_rename_inside_operation_types_is_not_a_change(pair):
    before, after = pair(
        _sd("T", [CUSTOMER, ORDER], [_call("route(gw, all)"), _return("done")]),
        prepare=lambda ed: ed.add_operation("Order", "+route(gw : Gateway, all : List<Gateway>) : Gateway"))
    _rename_class(after, "Gateway", "PaymentGateway")
    assert compare_sequence_files(before, after) == IDENTICAL
    _rename(after, "MODEL_ELEMENT", _element(after, "T", "Message", "done"), "ok")
    assert _only_change(before, after)["flow"] == [
        "  [call] Customer -> order:Order: route(gw : PaymentGateway, all : List<PaymentGateway>) : PaymentGateway",
        "- [return] order:Order -> Customer: done",
        "+ [return] order:Order -> Customer: ok",
    ]


@pytest.mark.parametrize("old", ["Alpha", "Zeta"])
def test_removed_participant_keeps_its_own_name_when_another_class_takes_it(pair, old):
    before, after = pair(
        _sd("T", [CUSTOMER, {"name": "b", "class": old}, {"name": "gone", "class": "Beta"}], []),
        prepare=lambda ed: (ed.add_class(old), ed.add_class("Beta")))
    with closing(Project(after)) as p:
        beta = p.find_class("Beta").id
    # delete Beta with its lifeline, rename the other class to Beta; the remaining lifeline is still "b"
    _sql(after, "delete from MODEL_ELEMENT where ID in (?, ?)", (beta, _element(after, "T", "InteractionLifeLine", "gone")))
    _rename_class(after, old, "Beta")
    # both before-lifelines are "b : Beta" once the renamed class is read as Beta
    _rename(before, "MODEL_ELEMENT", _element(before, "T", "InteractionLifeLine", "gone"), "b")
    assert _only_change(before, after) == {"name": "T", "participants": {"added": [], "removed": ["b : Beta"]}}


def test_removed_participant_of_a_renamed_class_is_shown_with_the_old_class_name(pair):
    before, after = pair(_sd("T", [CUSTOMER, {"name": "gateway", "class": "Gateway"}], []))
    _sql(after, "delete from MODEL_ELEMENT where ID=?", (_element(after, "T", "InteractionLifeLine"),))
    _rename_class(after, "Gateway", "PaymentGateway")
    assert _only_change(before, after) == {
        "name": "T", "participants": {"added": [], "removed": ["gateway : Gateway"]}}


def test_participants_are_counted_when_they_look_the_same(pair):
    before, after = pair(_sd("T", [CUSTOMER, {"name": "", "class": "Order"}, {"name": "b", "class": "Order"}], []))
    _rename(after, "MODEL_ELEMENT", _element(after, "T", "InteractionLifeLine", "b"), "")
    assert _only_change(before, after)["participants"] == {"added": [":Order"], "removed": ["b : Order"]}


@pytest.mark.parametrize("name,classifier,participant,endpoint", [
    ("order", '"External"', "order : External", "order:External"),
    ("", '"External"', ":External", ":External"),
    ("order", None, "order", "order"),
    ("", None, ":?", ":?"),
])
def test_lifelines_without_a_class_element(pair, name, classifier, participant, endpoint):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a")]))
    rid = _element(after, "T", "InteractionLifeLine")
    _rename(after, "MODEL_ELEMENT", rid, name)

    def unbind(obj):
        obj.remove("baseClassifier")
        if classifier:
            obj.set("baseClassifier_string", Raw(classifier))
    _change(after, "MODEL_ELEMENT", rid, unbind)
    assert _only_change(before, after) == {
        "name": "T",
        "participants": {"added": [participant], "removed": ["order : Order"]},
        "flow": ["- [signal] Customer -> order:Order: a", f"+ [signal] Customer -> {endpoint}: a"],
    }


# ================================================================== R5: messages
def test_every_message_kind_has_its_own_line(flow_of):
    created = {"name": "extra", "class": "Order", "created": True}
    created2 = {"name": "plain", "class": "OrderItem", "created": True}
    assert flow_of([CUSTOMER, ORDER, created, created2], [
        _call("addItem(item)"),
        {"type": "self", "on": "order", "operation": "total()"},
        {"type": "create", "from": "order", "to": "extra", "constructor": "Order(customer)"},
        {"type": "create", "from": "order", "to": "plain"},
        _signal("notify", "order", "Customer"),
        _return("done"),
        _call("total()"),
        _return(""),
        {"type": "found", "to": "order", "operation": "total()"},
    ]) == [
        "[call] Customer -> order:Order: addItem(item : OrderItem)",
        "[self] order:Order -> order:Order: total() : double",
        "[create] order:Order -> extra:Order: Order(customer : Customer)",
        "[create] order:Order -> plain:OrderItem: create",
        "[signal] order:Order -> Customer: notify",
        "[return] order:Order -> Customer: done",
        "[call] Customer -> order:Order: total() : double",
        "[return] order:Order -> Customer",
        "[found] Gate -> order:Order: total() : double",
    ]


def test_named_create_and_unnamed_signal_labels(flow_of):
    created = {"name": "item", "class": "OrderItem", "created": True}

    def change(path):
        _rename(path, "MODEL_ELEMENT", _element(path, "T", "Message", "create"), "make item")
        _rename(path, "MODEL_ELEMENT", _element(path, "T", "Message", "ping"), "")
    assert flow_of([CUSTOMER, ORDER, created], [
        _call("total()"), {"type": "create", "from": "order", "to": "item"}, _signal("ping", "order", "Customer"),
    ], change) == [
        "[call] Customer -> order:Order: total() : double",
        "[create] order:Order -> item:OrderItem: make item",
        "[signal] order:Order -> Customer",
    ]


def test_destroy_message_is_shown(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("end")]))
    destroy = Obj("AT00000000000001", "Destroy", "ActionTypeDestroy", [("_modelEditable", Raw("T"))])
    _change(after, "MODEL_ELEMENT", _element(after, "T", "Message"), lambda o: o.set("actionType", destroy))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- [signal] Customer -> order:Order: end",
        "+ [destroy] Customer -> order:Order: end",
    ]}


def test_gates_are_not_participants(rebuilt):
    before, after = rebuilt(_sd("T", [ORDER], []),
                            _sd("T", [ORDER], [{"type": "found", "to": "order", "operation": "total()"}]))
    assert _only_change(before, after) == {
        "name": "T", "flow": ["+ [found] Gate -> order:Order: total() : double"]}


@pytest.mark.parametrize("end,line", [
    ("from", "[signal] ? -> order:Order: a"),
    ("to", "[signal] Customer -> ?: a"),
])
def test_message_with_one_unknown_end_still_belongs_to_the_diagram(pair, end, line):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a")]))
    _change(after, "MODEL_ELEMENT", _element(after, "T", "Message"),
            lambda o: o.get(end).set("EndModelElement", ref("NOSUCHELEMENT001")))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- [signal] Customer -> order:Order: a", "+ " + line]}


def test_message_inserted_at_the_start_is_the_only_difference(rebuilt):
    parts = [CUSTOMER, ORDER]
    rest = [_call("total()"), _return("sum"), _signal("bye")]
    before, after = rebuilt(_sd("T", parts, rest), _sd("T", parts, [_signal("hello")] + rest))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "+ [signal] Customer -> order:Order: hello",
        "  [call] Customer -> order:Order: total() : double",
        "  [return] order:Order -> Customer: sum",
        "  [signal] Customer -> order:Order: bye",
    ]}


def test_sequence_numbers_alone_are_not_a_difference(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a"), _signal("b")]))
    _change(after, "MODEL_ELEMENT", _element(after, "T", "Message", "a"), _set(sequenceNumber='"7.3"'))
    assert compare_sequence_files(before, after) == IDENTICAL


@pytest.mark.parametrize("new,signature", [
    ("+pay(amount : int) : boolean", "pay(amount : int) : boolean"),
    ("+charge(amount : double) : boolean", "charge(amount : double) : boolean"),
    ("+pay(amount : double) : void", "pay(amount : double)"),
])
def test_changed_operation_is_reported_on_the_calling_message(files, new, signature):
    before, after = files
    _edit(after, lambda ed: ed.change_operation("OnlineGateway", "pay", new))
    assert _only_change(before, after) == {"name": PAY, "flow": [
        "  ref SD01 Place order [Customer, order:Order]",
        "  [call] Customer -> order:Order: processPayment(gateway : OnlineGateway)",
        "  loop [unpaid]",
        "-   [call] order:Order -> gateway:OnlineGateway: pay(amount : double) : boolean",
        f"+   [call] order:Order -> gateway:OnlineGateway: {signature}",
        "    [return] gateway:OnlineGateway -> order:Order: true",
        "  [return] order:Order -> Customer: ok",
    ]}


def test_constructor_renamed_with_its_class_is_not_a_change(pair):
    created = {"name": "l", "class": "Legacy", "created": True}
    before, after = pair(
        _sd("T", [CUSTOMER, created], [{"type": "create", "from": "Customer", "to": "l", "constructor": "Legacy(x)"}]),
        prepare=lambda ed: ed.add_class("Legacy", operations=["+Legacy(x : int)"]))
    _rename_class(after, "Legacy", "Modern", constructor=True)
    assert compare_sequence_files(before, after) == IDENTICAL


# ================================================================== R6: fragments
def _loop(guard, *items):
    return {"type": "loop", "guard": guard, "items": list(items)}


def _opt(guard, *items):
    return {"type": "opt", "guard": guard, "items": list(items)}


def _alt(*operands):
    return {"type": "alt", "operands": [{"guard": g, "items": list(items)} for g, items in operands]}


def test_fragments_nest_and_indent(flow_of):
    assert flow_of([CUSTOMER, ORDER], [
        _signal("first"),
        _alt(("big", [_signal("a"), _loop("each", _signal("b"), _opt("", _signal("c"))), _signal("d")]),
             ("small", [_signal("e")]),
             ("else", [_signal("f")]),
             ("", [_signal("g")])),
        _signal("last"),
    ]) == [
        "[signal] Customer -> order:Order: first",
        "alt [big]",
        "  [signal] Customer -> order:Order: a",
        "  loop [each]",
        "    [signal] Customer -> order:Order: b",
        "    opt",
        "      [signal] Customer -> order:Order: c",
        "  [signal] Customer -> order:Order: d",
        "else [small]",
        "  [signal] Customer -> order:Order: e",
        "else",
        "  [signal] Customer -> order:Order: f",
        "else",
        "  [signal] Customer -> order:Order: g",
        "[signal] Customer -> order:Order: last",
    ]


@pytest.mark.parametrize("code,op", [
    ("66", "assert"), ("67", "break"), ("68", "consider"), ("69", "critical"), ("70", "ignore"), ("71", "loop"),
    ("72", "neg"), ("73", "opt"), ("74", "par"), ("75", "seq"), ("76", "strict"), ("99", "op99"), ("weird", "weird"),
])
def test_every_operator_repeats_its_name_for_further_operands(flow_of, code, op):
    assert flow_of(
        [CUSTOMER, ORDER],
        [_alt(("g1", [_signal("a")]), ("else", [_signal("b")]), ("", [_signal("c")]))],
        lambda path: _change(path, "MODEL_ELEMENT", _element(path, "T", "CombinedFragment"),
                             _set(interactionOperator=code)),
    ) == [
        f"{op} [g1]", "  [signal] Customer -> order:Order: a",
        f"{op} [else]", "  [signal] Customer -> order:Order: b",
        f"{op}", "  [signal] Customer -> order:Order: c",
    ]


def test_missing_operator_is_alt_and_missing_guard_is_empty(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_loop("g", _signal("a"))]))
    _change(after, "MODEL_ELEMENT", _element(after, "T", "CombinedFragment"), lambda o: o.remove("interactionOperator"))
    _change(after, "MODEL_ELEMENT", _element(after, "T", "InteractionOperand"), lambda o: o.remove("guard"))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- loop [g]", "+ alt", "    [signal] Customer -> order:Order: a"]}


def test_guard_edit_keeps_the_messages_inside_as_context(files):
    before, after = files
    _change(after, "MODEL_ELEMENT", _operand(after, PAY, "unpaid"),
            lambda o: o.get("guard").set("constraint", Raw('" attempts < 3 "')))
    assert _only_change(before, after) == {"name": PAY, "flow": [
        "  ref SD01 Place order [Customer, order:Order]",
        "  [call] Customer -> order:Order: processPayment(gateway : OnlineGateway)",
        "- loop [unpaid]",
        "+ loop [attempts < 3]",
        "    [call] order:Order -> gateway:OnlineGateway: pay(amount : double) : boolean",
        "    [return] gateway:OnlineGateway -> order:Order: true",
        "  [return] order:Order -> Customer: ok",
    ]}


def test_message_moved_to_the_other_branch(rebuilt):
    a, b, m = _signal("a"), _signal("b"), _signal("moved")
    parts = [CUSTOMER, ORDER]
    before, after = rebuilt(_sd("T", parts, [_alt(("ok", [a, m]), ("else", [b]))]),
                            _sd("T", parts, [_alt(("ok", [a]), ("else", [b, m]))]))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "  alt [ok]",
        "    [signal] Customer -> order:Order: a",
        "-   [signal] Customer -> order:Order: moved",
        "  else",
        "    [signal] Customer -> order:Order: b",
        "+   [signal] Customer -> order:Order: moved",
    ]}


def test_message_moved_out_of_a_fragment_changes_its_nesting(rebuilt):
    parts = [CUSTOMER, ORDER]
    before, after = rebuilt(_sd("T", parts, [_loop("g", _signal("a"), _signal("b"))]),
                            _sd("T", parts, [_loop("g", _signal("a")), _signal("b")]))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "  loop [g]",
        "    [signal] Customer -> order:Order: a",
        "-   [signal] Customer -> order:Order: b",
        "+ [signal] Customer -> order:Order: b",
    ]}


def test_fragment_without_operands_is_one_line(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_loop("g", _signal("a"))]))
    operand = _element(after, "T", "InteractionOperand")
    _sql(after, "delete from MODEL_ELEMENT where ID in (?, ?)", (operand, _element(after, "T", "Message")))
    _change(after, "MODEL_ELEMENT", _element(after, "T", "CombinedFragment"), lambda o: o.remove("Child"))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- loop [g]", "-   [signal] Customer -> order:Order: a", "+ loop"]}


def test_operands_follow_the_child_list(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_alt(("x", [_signal("a")]), ("y", [_signal("b")]))]))
    _change(after, "MODEL_ELEMENT", _element(after, "T", "CombinedFragment"), lambda o: o.get("Child").items.reverse())
    assert _after_lines(before, after) == [
        "alt [y]", "  [signal] Customer -> order:Order: b", "else [x]", "  [signal] Customer -> order:Order: a"]


def test_operands_missing_from_the_child_list_are_found_by_parent_in_id_order(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_alt(("x", [_signal("a")]), ("y", [_signal("b")]))]))
    label = {"x": "a", "y": "b"}
    first, second = sorted("xy", key=lambda g: _operand(after, "T", g))
    fragment = _element(after, "T", "CombinedFragment")
    for path in (before, after):        # the list in "before" holds the same order explicitly
        ids = {g: next(i for i in _refs(path, fragment) if ref_id(i) == _operand(path, "T", g)) for g in "xy"}
        _change(path, "MODEL_ELEMENT", fragment, lambda o: o.set("Child", Lst([ref(ids[first]), ref(ids[second])])))
    _change(after, "MODEL_ELEMENT", fragment, lambda o: o.remove("Child"))
    assert compare_sequence_files(before, after) == IDENTICAL
    _change(before, "MODEL_ELEMENT", _operand(before, "T", first), lambda o: o.get("guard").set("constraint", Raw('"q"')))
    assert _only_change(before, after)["flow"] == [
        "- alt [q]", f"+ alt [{first}]", f"    [signal] Customer -> order:Order: {label[first]}",
        f"  else [{second}]", f"    [signal] Customer -> order:Order: {label[second]}"]


def _refs(path, rid):
    with closing(Project(path)) as p:
        return p.me[rid].obj.refs("Child")


# ================================================================== R7: refs
def test_ref_covers_are_sorted_and_changes_are_reported(rebuilt):
    parts = [CUSTOMER, ORDER, GATEWAY]

    def spec(covers):
        return _sd("T", parts, [{"type": "ref", "diagram": PLACE, "covers": covers}])
    before, after = rebuilt(spec(["order", "Customer"]), spec(["Customer", "order", "gateway"]))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- ref SD01 Place order [Customer, order:Order]",
        "+ ref SD01 Place order [Customer, gateway:OnlineGateway, order:Order]",
    ]}


def test_ref_without_covers_and_inside_an_operand(flow_of):
    assert flow_of(
        [CUSTOMER, ORDER],
        [_loop("g", _signal("a"), {"type": "ref", "diagram": PLACE, "covers": ["order"]}, _signal("b"))],
        lambda path: _change(path, "MODEL_ELEMENT", _element(path, "T", "InteractionOccurrence"),
                             lambda o: o.remove("coveredLifeLines")),
    ) == [
        "loop [g]",
        "  [signal] Customer -> order:Order: a",
        "  ref SD01 Place order",
        "  [signal] Customer -> order:Order: b",
    ]


def test_ref_pointed_at_another_diagram_is_a_change(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [{"type": "ref", "diagram": PLACE, "covers": ["order"]}]))
    with closing(Project(after)) as p:
        frame = _frame(p, PAY)
    _change(after, "MODEL_ELEMENT", _element(after, "T", "InteractionOccurrence"),
            lambda o: o.set("refersTo", ref(frame)))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- ref SD01 Place order [order:Order]", "+ ref SD02 Pay order [order:Order]"]}


@pytest.mark.parametrize("name,shown", [("Somewhere", "Somewhere"), ("", "?")])
def test_ref_to_an_unknown_diagram_shows_its_own_name(pair, name, shown):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [{"type": "ref", "diagram": PLACE, "covers": ["order"]}]))
    rid = _element(after, "T", "InteractionOccurrence")
    _rename(after, "MODEL_ELEMENT", rid, name)
    _change(after, "MODEL_ELEMENT", rid, lambda o: o.set("refersTo", ref("NOSUCHFRAME00001")))
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- ref SD01 Place order [order:Order]", f"+ ref {shown} [order:Order]"]}


def test_ref_covers_follow_class_renames(files):
    before, after = files
    _rename_class(after, "Order", "Purchase", constructor=True)
    assert compare_sequence_files(before, after) == IDENTICAL


def test_ref_to_a_renamed_diagram_in_a_folder_is_not_a_change(pair):
    parts = [CUSTOMER, ORDER]
    before, after = pair(_sd("Target", parts, [_signal("a")], folder="Diagrams"),
                         _sd("T", parts, [{"type": "ref", "diagram": "Target", "covers": ["order"]}]))
    _rename_diagram(after, "Target", "Goal")
    assert compare_sequence_files(before, after) == {"identical": False, "diagrams": {
        **NOTHING, "renamed": [{"from": "Target", "to": "Goal"}]}}


# ================================================================== R8: vertical order
def test_messages_follow_their_position_not_their_number(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a"), _signal("b"), _signal("c")]))
    _set_message_y(after, _element(after, "T", "Message", "a"), 2000)
    assert _only_change(before, after) == {"name": "T", "flow": [
        "- [signal] Customer -> order:Order: a",
        "  [signal] Customer -> order:Order: b",
        "  [signal] Customer -> order:Order: c",
        "+ [signal] Customer -> order:Order: a",
    ]}


def test_fragments_and_refs_are_ordered_with_the_messages_around_them(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [
        {"type": "ref", "diagram": PLACE, "covers": ["order"]}, _signal("a"), _loop("g", _signal("b")), _signal("c")]))
    for mtype, y in (("InteractionOccurrence", 3000), ("CombinedFragment", 1)):
        shape = _shape(after, _element(after, "T", mtype))
        _change(after, "DIAGRAM_ELEMENT", shape.id, _set(y=y))
    assert _after_lines(before, after) == [
        "loop [g]",
        "  [signal] Customer -> order:Order: b",
        "[signal] Customer -> order:Order: a",
        "[signal] Customer -> order:Order: c",
        "ref SD01 Place order [order:Order]",
    ]


def _nest_shape(path, child_model, parent_model):
    """Store a shape the way VP does for nested fragments: child of the parent shape, relative coordinates."""
    child, parent = _shape(path, child_model), _shape(path, parent_model)
    with closing(Project(path)) as p:
        (cx, cy), (px, py) = p.geometry(p.de[child.id])[:2], p.geometry(p.de[parent.id])[:2]
    _change(path, "DIAGRAM_ELEMENT", child.id, _set(x=cx - px, y=cy - py, _parent=f"<{child.diagram}:{parent.id}>"))
    _sql(path, "update DIAGRAM_ELEMENT set PARENT_ID=? where ID=?", (parent.id, child.id))


def test_relative_coordinates_of_nested_shapes_are_added_up(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [
        _signal("a"),
        _loop("outer", _signal("b"), {"type": "ref", "diagram": PLACE, "covers": ["order"]}, _signal("c"))]))
    _nest_shape(after, _element(after, "T", "InteractionOccurrence"), _operand(after, "T", "outer"))
    assert compare_sequence_files(before, after) == IDENTICAL


def test_shape_parent_cycle_does_not_hang(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_loop("g", _signal("a"))]))
    fragment = _shape(after, _element(after, "T", "CombinedFragment")).id
    operand = _shape(after, _operand(after, "T", "g")).id
    for path in (before, after):
        _sql(path, "update DIAGRAM_ELEMENT set PARENT_ID=? where ID=?", (operand, fragment))
        _sql(path, "update DIAGRAM_ELEMENT set PARENT_ID=? where ID=?", (fragment, operand))
    code = ("import sys; from vpp_mcp.compare_seq import compare_sequence_files as c; "
            "sys.exit(0 if c(sys.argv[1], sys.argv[2])['identical'] else 1)")
    root = os.path.dirname(os.path.dirname(os.path.abspath(server.__file__)))
    done = subprocess.run([sys.executable, "-c", code, before, after], cwd=root, timeout=60)
    assert done.returncode == 0


def test_messages_without_shapes_fall_back_to_numeric_sequence_order(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("m%d" % i) for i in range(1, 13)]))
    _sql(after, "delete from DIAGRAM_ELEMENT where SHAPE_TYPE='Message' and DIAGRAM_ID=?", (_diagram_id(after, "T"),))
    assert compare_sequence_files(before, after) == IDENTICAL


def test_message_at_the_same_height_is_ordered_by_number(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("m%d" % i) for i in range(1, 13)]))
    for i in range(1, 13):
        _set_message_y(after, _element(after, "T", "Message", "m%d" % i), 500)
    assert compare_sequence_files(before, after) == IDENTICAL


def test_message_without_a_shape_goes_after_those_with_one(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a"), _signal("b")]))
    _sql(after, "delete from DIAGRAM_ELEMENT where ID=?", (_shape(after, _element(after, "T", "Message", "a")).id,))
    assert _after_lines(before, after) == [
        "[signal] Customer -> order:Order: b", "[signal] Customer -> order:Order: a"]


def test_message_without_points_uses_its_own_shape_position(pair):
    before, after = pair(_sd("T", [CUSTOMER, ORDER], [_signal("a"), _signal("b")]))

    def fn(obj):
        obj.remove("_points")
        obj.set("y", Raw("5000"))
    _change(after, "DIAGRAM_ELEMENT", _shape(after, _element(after, "T", "Message", "a")).id, fn)
    assert _after_lines(before, after) == [
        "[signal] Customer -> order:Order: b", "[signal] Customer -> order:Order: a"]


# ================================================================== R9: flow diff
def test_removed_lines_keep_old_names_and_context_uses_new_ones(pair):
    parts = [ORDER, {"name": "gateway", "class": "Gateway"}]
    before, after = pair(_sd("T", parts, [
        {"type": "found", "to": "order", "operation": "total()"},
        _call("pay(amount)", "order", "gateway"),
        _return("yes", "gateway", "order"),
        _signal("extra", "order", "gateway")]))
    _sql(after, "delete from MODEL_ELEMENT where ID=?", (_element(after, "T", "Message", "extra"),))
    _rename_class(after, "Gateway", "PaymentGateway")
    assert _only_change(before, after) == {"name": "T", "flow": [
        "  [found] Gate -> order:Order: total() : double",
        "  [call] order:Order -> gateway:PaymentGateway: pay(amount : double) : boolean",
        "  [return] gateway:PaymentGateway -> order:Order: yes",
        "- [signal] order:Order -> gateway:Gateway: extra",
    ]}


def test_removed_ref_keeps_the_old_diagram_name(files):
    before, after = files
    _rename_diagram(after, PLACE, "SD01 Submit order")
    _sql(after, "delete from MODEL_ELEMENT where ID=?", (_element(after, PAY, "InteractionOccurrence"),))
    changed = compare_sequence_files(before, after)["diagrams"]["changed"]
    assert [c["name"] for c in changed] == [PAY]
    assert changed[0]["flow"][0] == "- ref SD01 Place order [Customer, order:Order]"
    assert all(line.startswith("  ") for line in changed[0]["flow"][1:])


def test_replaced_block_lists_removed_lines_before_added_ones(rebuilt):
    parts = [CUSTOMER, ORDER]
    before, after = rebuilt(_sd("T", parts, [_signal(x) for x in ("s", "a", "b", "e")]),
                            _sd("T", parts, [_signal(x) for x in ("s", "c", "d", "e")]))
    assert [(line[0], line[-1]) for line in _only_change(before, after)["flow"]] == [
        (" ", "s"), ("-", "a"), ("-", "b"), ("+", "c"), ("+", "d"), (" ", "e")]


def test_long_repetitive_flow_reports_only_the_inserted_message(rebuilt):
    parts = [CUSTOMER, ORDER]
    ticks = [_signal("tick")] * 210
    before, after = rebuilt(_sd("T", parts, ticks), _sd("T", parts, [_signal("start")] + ticks))
    assert _only_change(before, after)["flow"] == (
        ["+ [signal] Customer -> order:Order: start"] + ["  [signal] Customer -> order:Order: tick"] * 210)


# ================================================================== R10: ignored aspects
def test_layout_changes_that_keep_the_order_are_ignored(files):
    before, after = files
    with closing(Project(after)) as p:
        did = p.find_diagram(PAY).id
        shapes = [(s.id, p.geometry(s)) for s in p.shapes_on(did)]
    for sid, (x, y, w, h) in shapes:
        _change(after, "DIAGRAM_ELEMENT", sid, _set(x=1000 - x, y=y + 300, width=w + 20, height=h + 15))
    assert compare_sequence_files(before, after) == IDENTICAL


def test_folder_placement_is_ignored(rebuilt):
    parts, items = [CUSTOMER, ORDER], [
        {"type": "ref", "diagram": PLACE, "covers": ["order"]}, _loop("g", _signal("a"))]
    before, after = rebuilt(_sd("T", parts, items), _sd("T", parts, items, folder="Diagrams/Sequence"))
    assert compare_sequence_files(before, after) == IDENTICAL
    assert compare_sequence_files(after, before) == IDENTICAL


def test_class_model_and_class_diagram_edits_are_ignored(files):
    before, after = files

    def fn(ed):
        ed.add_attribute("Order", "-extra : int")
        ed.add_operation("Order", "+close() : void")
        ed.add_class("Coupon")
        ed.add_class_diagram("Another class diagram")
    _edit(after, fn)
    assert compare_sequence_files(before, after) == IDENTICAL


def test_lifelines_covered_by_a_fragment_are_ignored(files):
    before, after = files
    _change(after, "MODEL_ELEMENT", _element(after, PAY, "CombinedFragment"), lambda o: o.remove("coveredLifeLines"))
    assert compare_sequence_files(before, after) == IDENTICAL


# ================================================================== R11: documentation
@pytest.mark.parametrize("readme", ["README.md", "README.pl.md"])
def test_readme_lists_the_tool_and_the_modules(readme):
    root = Path(server.__file__).resolve().parent.parent
    lines = (root / readme).read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith("|")]
    at = next(i for i, line in enumerate(rows) if line.startswith("| `vpp_compare` |"))
    assert rows[at + 1].startswith("| `vpp_compare_sequence_diagrams` |")
    for module in ("`vpp_mcp/compare.py`", "`vpp_mcp/compare_seq.py`"):
        assert any(module in line.split("|")[1] for line in rows), module
