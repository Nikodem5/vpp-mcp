"""Comparing sequence diagrams through the MCP tools, the way a user works with two versions of a project."""
import json
import os
import shutil
import sqlite3

import pytest

from vpp_mcp import server
from vpp_mcp.notation import dump, parse


def _ok(message):
    assert not message.startswith("BŁĄD"), message
    return message


def _rename_row(path, table, old, new, mtype=None):
    """A rename as VP stores it: NAME column and definition header, same ID."""
    c = sqlite3.connect(path)
    try:
        where = "NAME=?" + (" and MODEL_TYPE='%s'" % mtype if mtype else "")
        rows = c.execute(f"select ID, DEFINITION from {table} where {where}", (old,)).fetchall()
        assert len(rows) == 1
        rid, raw = rows[0]
        obj = parse(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
        obj.name, obj.name_raw = new, None
        c.execute(f"update {table} set NAME=?, DEFINITION=? where ID=?", (new, dump(obj).encode("utf-8"), rid))
        c.commit()
    finally:
        c.close()


def _compare(before, after, *diagram):
    return json.loads(server.vpp_compare_sequence_diagrams(before, after, *diagram))


def _pay_order(ref_name, items_before_call=(), guard="unpaid", extra=()):
    return {
        "name": "SD02 Pay order",
        "participants": [{"actor": "Customer"}, {"name": "order", "class": "Order"},
                         {"name": "gateway", "class": "OnlineGateway"}, *extra],
        "items": [
            {"type": "ref", "diagram": ref_name, "covers": ["Customer", "order"]},
            *items_before_call,
            {"type": "call", "from": "Customer", "to": "order", "operation": "processPayment(gateway)"},
            {"type": "loop", "guard": guard, "items": [
                {"type": "call", "from": "order", "to": "gateway", "operation": "pay(amount)"},
                {"type": "return", "from": "gateway", "to": "order", "label": "true"},
            ]},
            {"type": "return", "from": "order", "to": "Customer", "label": "ok"},
        ],
    }


def _simple(name):
    return {"name": name, "participants": [{"actor": "Customer"}, {"name": "order", "class": "Order"}],
            "items": [{"type": "call", "from": "Customer", "to": "order", "operation": "total()"}]}


@pytest.fixture
def paths(tmp_path):
    return lambda name: str(tmp_path / (name + ".vpp"))


def test_full_report_of_an_edited_project(synthetic_vpp, paths):
    before, step, after = paths("before"), paths("step"), paths("after")
    _ok(server.vpp_edit_class_model(synthetic_vpp, paths("base"), [
        {"op": "add_class", "name": "AuditLog", "kind": "class"}]))
    _ok(server.vpp_add_sequence_diagrams(paths("base"), before, [_simple("SD00 Legacy")]))

    _ok(server.vpp_delete_sequence_diagram(before, step, "SD00 Legacy"))
    _rename_row(step, "DIAGRAM", "SD01 Place order", "SD01 Submit order")
    _ok(server.vpp_add_sequence_diagrams(step, after, [
        _pay_order("SD01 Submit order", guard="attempts < 3", extra=[{"name": "audit", "class": "AuditLog"}],
                   items_before_call=[{"type": "found", "to": "order", "operation": "total()"}]),
        _simple("SD03 Extra"),
    ], replace_existing=True))

    expected = {
        "identical": False,
        "diagrams": {
            "added": ["SD03 Extra"],
            "removed": ["SD00 Legacy"],
            "renamed": [{"from": "SD01 Place order", "to": "SD01 Submit order"}],
            "changed": [{
                "name": "SD02 Pay order",
                "participants": {"added": ["audit : AuditLog"], "removed": []},
                "flow": [
                    "  ref SD01 Submit order [Customer, order:Order]",
                    "+ [found] Gate -> order:Order: total() : double",
                    "  [call] Customer -> order:Order: processPayment(gateway : OnlineGateway)",
                    "- loop [unpaid]",
                    "+ loop [attempts < 3]",
                    "    [call] order:Order -> gateway:OnlineGateway: pay(amount : double) : boolean",
                    "    [return] gateway:OnlineGateway -> order:Order: true",
                    "  [return] order:Order -> Customer: ok",
                ],
            }],
        },
    }
    assert _compare(before, after) == expected
    assert _compare(before, after) == expected                          # repeated calls agree
    assert _compare(before, after, "SD02 Pay order") == {
        "identical": False,
        "diagrams": {"added": [], "removed": [], "renamed": [], "changed": expected["diagrams"]["changed"]}}
    assert json.loads(server.vpp_compare(before, after))["identical"] is True   # class models are the same


def test_class_rename_and_regenerated_diagram_together(synthetic_vpp, paths):
    before, renamed, after = paths("before"), paths("renamed"), paths("after")
    _ok(server.vpp_edit_class_model(synthetic_vpp, before, [
        {"op": "change_operation", "class": "Order", "name": "processPayment",
         "text": "+processPayment(gateway : OnlineGateway) : void"}]))      # now bound to the existing class
    shutil.copyfile(before, renamed)
    _rename_row(renamed, "MODEL_ELEMENT", "OnlineGateway", "WebGateway", "Class")
    assert _compare(before, renamed)["identical"] is True
    assert json.loads(server.vpp_compare(before, renamed))["classes"]["renamed"] == [
        {"from": "OnlineGateway", "to": "WebGateway"}]

    spec = _pay_order("SD01 Place order")
    spec["participants"][2]["class"] = "WebGateway"
    spec["items"][2]["items"].pop()                                     # no return from the gateway
    _ok(server.vpp_add_sequence_diagrams(renamed, after, [spec], replace_existing=True))
    assert _compare(before, after)["diagrams"] == {
        "added": [], "removed": [], "renamed": [], "changed": [{"name": "SD02 Pay order", "flow": [
            "  ref SD01 Place order [Customer, order:Order]",
            "  [call] Customer -> order:Order: processPayment(gateway : WebGateway)",
            "  loop [unpaid]",
            "    [call] order:Order -> gateway:WebGateway: pay(amount : double) : boolean",
            "-   [return] gateway:OnlineGateway -> order:Order: true",
            "  [return] order:Order -> Customer: ok",
        ]}]}


def test_compared_files_can_be_edited_right_after(synthetic_vpp, paths):
    work = paths("work")
    shutil.copyfile(synthetic_vpp, work)
    assert _compare(synthetic_vpp, work)["identical"] is True
    _ok(server.vpp_add_sequence_diagrams(work, work, [_simple("SD03")], overwrite_output=True))
    assert _compare(synthetic_vpp, work)["diagrams"]["added"] == ["SD03"]
    assert server.vpp_compare_sequence_diagrams(synthetic_vpp, work, "SD99").startswith("BŁĄD:")
    os.remove(work)
