"""Shared sequence and comparison helpers used by the sequence diagram comparison."""
import shutil
import sqlite3
from types import SimpleNamespace

import pytest

from vpp_mcp import compare, render_seq, sequence
from vpp_mcp.notation import Raw, dump, parse
from vpp_mcp.project import Project, Row, VppError


@pytest.fixture
def project(synthetic_vpp):
    p = Project(synthetic_vpp)
    yield p
    p.close()


def _rename_class(path, old, new):
    c = sqlite3.connect(path)
    try:
        rid, raw = c.execute(
            "select ID, DEFINITION from MODEL_ELEMENT where MODEL_TYPE='Class' and NAME=?", (old,)).fetchone()
        obj = parse(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
        obj.name, obj.name_raw = new, None
        c.execute("update MODEL_ELEMENT set NAME=?, DEFINITION=? where ID=?", (new, dump(obj).encode("utf-8"), rid))
        c.commit()
    finally:
        c.close()
    return rid


# ------------------------------------------------------------------ R1: operators
def test_operator_name_lists_all_uml_operators():
    assert sequence.OPERATOR_NAME == {
        65: "alt", 66: "assert", 67: "break", 68: "consider", 69: "critical", 70: "ignore",
        71: "loop", 72: "neg", 73: "opt", 74: "par", 75: "seq", 76: "strict",
    }


def test_writable_operators_stay_alt_loop_opt():
    # passes only together with the full read table
    assert len(sequence.OPERATOR_NAME) == 12
    assert sequence.OPERATOR == {"alt": 65, "loop": 71, "opt": 73}


# ------------------------------------------------------------------ R2: message kinds
def _action(typ):
    return '\tactionType={AT:"A":%s {\n\t\t_modelEditable=T;\n\t}};\n' % typ


@pytest.mark.parametrize("body,expected", [
    (_action("ActionTypeDestroy"), "destroy"),
    (_action("ActionTypeCall"), "call"),
    (_action("ActionTypeReturn"), "return"),
    (_action("ActionTypeSend"), "signal"),
    ("", "signal"),
    ("\ttype=2;\n", "create"),
    ("\ttype=3;\n", "self"),
    (_action("ActionTypeCall") + "\ttype=2;\n", "create"),
    (_action("ActionTypeCall") + "\ttype=3;\n", "self"),
])
def test_message_kind_classifies_action_types(body, expected):
    assert sequence.message_kind(parse("M:NULL:Message {\n" + body + "}")) == expected


# ------------------------------------------------------------------ R3: operation signatures
_CLASS = (
    'C:"Legacy":Class {\n'
    '\tChild=(\n'
    '\t\t{AT1:"size":Attribute {\n\t\t\ttype_string="int";\n\t\t}}, \n'
    '\t\t{OP1:"doIt":Operation {\n\t\t\treturnType_string="void";\n\t\t}}, \n'
    '\t\t{OP2:"untyped":Operation {\n\t\t\t_modelEditable=T;\n\t\t}}, \n'
    '\t\t{OP3:"count":Operation {\n\t\t\treturnType_string="int";\n\t\t}}, \n'
    '\t\t{OP4:"pay":Operation {\n'
    '\t\t\treturnType_string="boolean";\n'
    '\t\t\tChild=(\n'
    '\t\t\t\t{P1:"amount":Parameter {\n\t\t\t\t\ttype_string="double";\n\t\t\t\t}}, \n'
    '\t\t\t\t{P2:"note":Parameter {\n\t\t\t\t\ttype_string="String";\n\t\t\t\t}}\n'
    '\t\t\t);\n'
    '\t\t}}, \n'
    '\t\t{CTOR:"Legacy":Operation {\n'
    '\t\t\tChild=(\n'
    '\t\t\t\t{P3:"x":Parameter {\n\t\t\t\t\ttype_string="int";\n\t\t\t\t}}\n'
    '\t\t\t);\n'
    '\t\t}}, \n'
    '\t\t{TYPED:"Legacy":Operation {\n\t\t\treturnType_string="int";\n\t\t}}\n'
    '\t);\n'
    '}'
)


class _FakeProject:
    def __init__(self):
        self.me = {"C": Row("MODEL_ELEMENT", "C", parse(_CLASS), "Class", None, "Legacy")}

    def type_text(self, o, key="type"):
        if o.has(key + "_string"):
            return o.text(key + "_string")
        return "void" if key == "returnType" else ""


@pytest.mark.parametrize("ref,expected", [
    ("<C$OP1>", "doIt()"),
    ("<C$OP2>", "untyped()"),
    ("<C$OP3>", "count() : int"),
    ("<C$OP4>", "pay(amount : double, note : String) : boolean"),
    ("<C$CTOR>", "Legacy(x : int)"),
    ("<folder:C$OP3>", "count() : int"),
])
def test_op_signature_formats_parameters_and_return_type(ref, expected):
    assert sequence.op_signature(_FakeProject(), Raw(ref)) == expected


@pytest.mark.parametrize("ref", ["<broken>", "<C$NOPE>", "<NOPE$OP1>", "<C$AT1>"])
def test_op_signature_is_none_for_malformed_or_missing_operation(ref):
    assert sequence.op_signature(_FakeProject(), Raw(ref)) is None


@pytest.mark.parametrize("ref,owners,expected", [
    ("<C$CTOR>", {"C": ("Legacy", "Modern")}, "Modern(x : int)"),
    ("<C$TYPED>", {"C": ("Legacy", "Modern")}, "Legacy() : int"),      # has a return type: not a constructor
    ("<C$OP2>", {"C": ("Legacy", "Modern")}, "untyped()"),
    ("<C$CTOR>", {"OTHER": ("Legacy", "Modern")}, "Legacy(x : int)"),
    ("<C$CTOR>", {}, "Legacy(x : int)"),
])
def test_op_signature_renames_only_the_constructor_of_a_renamed_class(ref, owners, expected):
    assert sequence.op_signature(_FakeProject(), Raw(ref), owners) == expected


def test_render_seq_reuses_the_shared_op_signature():
    assert render_seq._op_signature is sequence.op_signature


# ------------------------------------------------------------------ R4: frames
def _diagram(root_frame):
    body = "" if root_frame is None else "\t_rootFrame=%s;\n" % root_frame
    return Row("DIAGRAM", "D", parse('D:"SD":InteractionDiagram {\n' + body + "}"), "InteractionDiagram", None, "SD")


@pytest.mark.parametrize("value", ["<F>", "<folder:F>", "<top:folder:F>"])
def test_root_frame_id_returns_the_bare_frame_id(value):
    assert sequence.root_frame_id(_diagram(value)) == "F"


@pytest.mark.parametrize("value", [None, "<>"])
def test_root_frame_id_raises_when_missing_or_empty(value):
    with pytest.raises(VppError):
        sequence.root_frame_id(_diagram(value))


def test_under_follows_parents_up_to_the_frame():
    parents = {"F": None, "CF": "F", "OP": "CF", "REF": "OP", "OTHER": None, "X": "Y", "Y": "X"}
    p = SimpleNamespace(me={i: SimpleNamespace(parent=q) for i, q in parents.items()})
    assert sequence.under(p, "REF", "F") is True
    assert sequence.under(p, "F", "F") is True
    assert sequence.under(p, "REF", "OTHER") is False
    assert sequence.under(p, "missing", "F") is False
    assert sequence.under(p, "X", "F") is False                         # a parent cycle ends


def test_under_finds_operand_children_of_a_real_diagram(project):
    pay = sequence.root_frame_id(project.find_diagram("SD02 Pay order"))
    place = sequence.root_frame_id(project.find_diagram("SD01 Place order"))
    operand = project.by_type("InteractionOperand")[0]
    assert sequence.under(project, operand.id, pay) is True
    assert sequence.under(project, operand.id, place) is False


def test_old_private_names_stay_as_aliases():
    assert sequence._root_frame_id is sequence.root_frame_id
    assert sequence._under is sequence.under
    assert compare._ProjectView is compare.ProjectView
    assert compare._diff_grouped is compare.diff_grouped


# ------------------------------------------------------------------ R5: comparison primitives
def test_project_view_resolves_renamed_ids_and_leaves_the_project_alone(project):
    gid = project.find_class("Gateway").id
    oid = project.find_class("Order").id
    view = compare.ProjectView(project, {gid: "PaymentGateway"})
    assert view.name_of(f"<{gid}>") == "PaymentGateway"
    assert view.name_of(f"<folder:{gid}>") == "PaymentGateway"
    assert view.name_of(f"<{oid}>") == "Order"
    assert project.name_of(f"<{gid}>") == "Gateway"


def test_diff_grouped_is_a_multiset_difference_with_payloads_from_each_side():
    before = [("k", "raw k", "1"), ("k", "raw k", "2"), ("gone", "raw gone", "3")]
    after = [("k", "new k", "1"), ("new", "raw new", "4")]
    added, removed = compare.diff_grouped(before, after)
    assert added == ["raw new"]
    assert sorted(removed) == ["raw gone", "raw k"]


def test_diff_grouped_uses_ids_to_pick_the_removed_payload():
    before = [("Beta", "Alpha", "persisting"), ("Beta", "Beta", "deleted")]
    after = [("Beta", "Beta", "persisting")]
    assert compare.diff_grouped(before, after) == ([], ["Beta"])


def test_renamed_class_info_lists_classes_renamed_under_the_same_id(synthetic_vpp, tmp_path):
    path = str(tmp_path / "after.vpp")
    shutil.copyfile(synthetic_vpp, path)
    gid = _rename_class(path, "Gateway", "PaymentGateway")
    before = Project(synthetic_vpp)
    try:
        after = Project(path)
        try:
            assert compare.renamed_class_info(before, after) == (
                {gid: "PaymentGateway"}, {gid: ("Gateway", "PaymentGateway")})
            assert compare.renamed_class_info(after, before) == (
                {gid: "Gateway"}, {gid: ("PaymentGateway", "Gateway")})
            assert compare.renamed_class_info(before, before) == ({}, {})
        finally:
            after.close()
    finally:
        before.close()


def test_renamed_class_info_skips_classes_present_in_one_file(synthetic_vpp, tmp_path):
    path = str(tmp_path / "after.vpp")
    shutil.copyfile(synthetic_vpp, path)
    c = sqlite3.connect(path)
    try:
        c.execute("delete from MODEL_ELEMENT where MODEL_TYPE='Class' and NAME='PremiumGateway'")
        c.execute("insert into MODEL_ELEMENT (ID, MODEL_TYPE, NAME, DEFINITION) values (?,?,?,?)",
                  ("NEWCLASS00000001", "Class", "Premium", b'NEWCLASS00000001:"Premium":Class {\n}'))
        c.commit()
    finally:
        c.close()
    before = Project(synthetic_vpp)
    try:
        after = Project(path)
        try:
            assert compare.renamed_class_info(before, after) == ({}, {})
        finally:
            after.close()
    finally:
        before.close()
