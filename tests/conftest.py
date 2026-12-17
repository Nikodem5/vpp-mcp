"""Shared test fixtures.

``synthetic_vpp`` is a small, self-contained Visual Paradigm project (SQLite ``.vpp``) built from the
minimal schema with the library's own :class:`~vpp_mcp.edit.Editor` and sequence builder.  It contains
primitive data types, a class diagram with classes/attributes/operations and associations,
generalizations, realizations and dependencies, plus two sequence diagrams (one referencing the other),
and it passes :func:`vpp_mcp.verify.verify` with zero issues.

``sample_vpp`` is the optional ``VPP_SAMPLE`` hook: tests marked ``@pytest.mark.sample`` skip when the
environment variable is unset and otherwise exercise an arbitrary real project.
"""
from __future__ import annotations

import os
import shutil
import sqlite3

import pytest

from vpp_mcp.edit import Editor
from vpp_mcp.sequence import build_sequence_diagrams
from vpp_mcp.verify import verify

DATATYPES = ("int", "String", "boolean", "double", "void")

_CUSTOMER_ID = "CL00000000000001"
_CUSTOMER_SHAPE = "SH00000000000001"
_CUSTOMER_VIEW = "VW00000000000001"

_MAIN_DIAGRAM = (
    'd1:"CD":ClassDiagram {\n'
    '\tpmCreateDateTime="1";\n'
    '\tdiagramPreviewData_id="p1";\n'
    '\tChild=(\n'
    '\t\t<d1:' + _CUSTOMER_SHAPE + '>\n'
    '\t);\n'
    '}'
)

_CUSTOMER_MODEL = (
    _CUSTOMER_ID + ':"Customer":Class {\n'
    '\t_modelEditable=T;\n'
    '\t_masterViewId="' + _CUSTOMER_SHAPE + '";\n'
    '\tpmAuthor="user";\n'
    '\tlastModifiedTime=1;\n'
    '\tpmCreateDateTime="1";\n'
    '\t_modelViews=(\n'
    '\t\t{' + _CUSTOMER_VIEW + ':"View":ModelView {\n'
    '\t\t\tcontainer=<d1>;\n'
    '\t\t\tview="' + _CUSTOMER_SHAPE + '";\n'
    '\t\t}}\n'
    '\t);\n'
    '\tpmLastModified="1";\n'
    '}'
)

_CUSTOMER_SHAPE_DEF = (
    _CUSTOMER_SHAPE + ':"Customer":Class {\n'
    '\tforeground=(\n'
    '\t\t0, \n'
    '\t\t0, \n'
    '\t\t0, \n'
    '\t\t255\n'
    '\t);\n'
    '\ty=40;\n'
    '\tx=40;\n'
    '\tmetaModelElement=<' + _CUSTOMER_ID + '>;\n'
    '\theight=60;\n'
    '\twidth=150;\n'
    '\t_captionUIModel=(\n'
    '\t\t@x=0;, \n'
    '\t\t@y=0;, \n'
    '\t\t@width=150;, \n'
    '\t\t@height=30;, \n'
    '\t\t@side=12;, \n'
    '\t\t@visible=T;, \n'
    '\t\t@internalWidth=-2147483648;, \n'
    '\t\t@internalHeight=-2147483648;\n'
    '\t);\n'
    '}'
)


def _refs(ids):
    return ", \n".join("\t\t<%s>" % i for i in ids)


def _seed_minimal(path: str) -> None:
    c = sqlite3.connect(path)
    c.executescript("""
create table MODEL_ELEMENT (ID, USER_ID, USER_ID_PARENT, MODEL_TYPE, PARENT_ID, NAME, DEFINITION, MIRROR_SOURCE, AUTHOR, CREATE_AT, LAST_MOD_AT);
create table DIAGRAM (ID, DIAGRAM_TYPE, PARENT_MODEL_ID, NAME, DEFINITION);
create table DIAGRAM_ELEMENT (ID, SHAPE_TYPE, DIAGRAM_ID, MODEL_ELEMENT_ID, COMPOSITE_MODEL_ELEMENT_ADDRESS, REF_MODEL_ELEMENT_ADDRESS, PARENT_ID, DEFINITION);
create table PROJECT_INFO (ID, NAME, DB_VERSION, PROJECT_VERSION, PROJECT_PATCH_NO, PROJECT_BUILD, TEAMWORK, DEFINITION, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION);
create table PROJECT_FILE (PATH, CONTENT, STATUS);
create table USER_ID_FORMAT (MODEL_TYPE, PREFIX, DIGITS, LAST_NUMERIC_VALUE);
create table TW_HISTORY (ID);
""")
    dt_ids = []
    for n, name in enumerate(DATATYPES, start=1):
        did = f"DT{n:014d}"
        dt_ids.append(did)
        definition = f'{did}:"{name}":DataType {{\n\tpmAuthor="user";\n}}'
        c.execute(
            "insert into MODEL_ELEMENT (ID, MODEL_TYPE, NAME, DEFINITION) values (?,?,?,?)",
            (did, "DataType", name, definition),
        )
    c.execute(
        "insert into MODEL_ELEMENT (ID, MODEL_TYPE, NAME, DEFINITION) values (?,?,?,?)",
        (_CUSTOMER_ID, "Class", "Customer", _CUSTOMER_MODEL),
    )
    c.execute(
        "insert into DIAGRAM_ELEMENT (ID, SHAPE_TYPE, DIAGRAM_ID, MODEL_ELEMENT_ID, PARENT_ID, DEFINITION) "
        "values (?,?,?,?,NULL,?)",
        (_CUSTOMER_SHAPE, "Class", "d1", _CUSTOMER_ID, _CUSTOMER_SHAPE_DEF),
    )
    root = (
        'rootModelElements:"rootModelElements":rootModelElements {\n'
        '\tChild=(\n' + _refs(dt_ids + [_CUSTOMER_ID]) + '\n\t);\n}'
    )
    diagrams = (
        'rootDiagrams:"rootDiagrams":rootDiagrams {\n'
        '\tChild=(\n\t\t<d1>\n\t);\n}'
    )
    c.execute(
        "insert into DIAGRAM values ('d1','ClassDiagram',NULL,'CD',?)",
        (_MAIN_DIAGRAM,),
    )
    c.execute(
        "insert into PROJECT_INFO (DB_VERSION, PROJECT_BUILD, ROOT_MODEL_ELEMENTS_DEFINITION, DIAGRAMS_DEFINITION) "
        "values ('1','b',?,?)",
        (root, diagrams),
    )
    c.commit()
    c.close()


_SD_PLACE_ORDER = {
    "name": "SD01 Place order",
    "participants": [
        {"actor": "Customer"},
        {"name": "order", "class": "Order"},
        {"name": "item", "class": "OrderItem"},
    ],
    "items": [
        {"type": "call", "from": "Customer", "to": "order", "operation": "addItem(item)"},
        {"type": "self", "on": "order", "operation": "total()"},
        {"type": "return", "from": "order", "to": "Customer", "label": "total"},
    ],
}

_SD_PAY_ORDER = {
    "name": "SD02 Pay order",
    "participants": [
        {"actor": "Customer"},
        {"name": "order", "class": "Order"},
        {"name": "gateway", "class": "OnlineGateway"},
    ],
    "items": [
        {"type": "ref", "diagram": "SD01 Place order", "covers": ["Customer", "order"]},
        {"type": "call", "from": "Customer", "to": "order", "operation": "processPayment(gateway)"},
        {
            "type": "loop",
            "guard": "unpaid",
            "items": [
                {"type": "call", "from": "order", "to": "gateway", "operation": "pay(amount)"},
                {"type": "return", "from": "gateway", "to": "order", "label": "true"},
            ],
        },
        {"type": "return", "from": "order", "to": "Customer", "label": "ok"},
    ],
}


def _build_synthetic(path: str) -> None:
    _seed_minimal(path)
    ed = Editor(path, author="me", seed=1)
    try:
        ed.add_attribute("Customer", "-id : int")
        ed.add_attribute("Customer", "-email : String")
        ed.add_operation("Customer", "+login(email : String, password : String) : boolean")
        ed.add_class(
            "Order", kind="class",
            attributes=["-note : String [0..1]"],
            operations=[
                "+Order(customer : Customer)",
                "+addItem(item : OrderItem) : void",
                "+total() : double",
                "+processPayment(gateway : OnlineGateway) : void",
            ],
            x=360, y=40,
        )
        ed.add_class(
            "OrderItem", kind="class",
            attributes=["-quantity : int", "-price : double"],
            operations=["+subtotal() : double"],
            x=680, y=40,
        )
        ed.add_class(
            "Gateway", kind="interface",
            operations=["+pay(amount : double) : boolean"],
            x=40, y=280,
        )
        ed.add_class(
            "OnlineGateway", kind="class",
            attributes=["-endpoint : String"],
            operations=["+pay(amount : double) : boolean"],
            x=360, y=280,
        )
        ed.add_class(
            "PremiumGateway", kind="class",
            attributes=["-fee : double"],
            operations=["+pay(amount : double) : boolean"],
            x=680, y=280,
        )
        ed.add_relationship(
            "association", "Customer", "Order",
            source_multiplicity="1", target_multiplicity="0..*", target_role="orders",
        )
        ed.add_relationship(
            "composition", "Order", "OrderItem",
            source_multiplicity="1", target_multiplicity="1..*", target_role="items",
        )
        ed.add_relationship("realization", "OnlineGateway", "Gateway")
        ed.add_relationship("generalization", "PremiumGateway", "OnlineGateway")
        ed.add_relationship("dependency", "Order", "Gateway", stereotype="use")
        build_sequence_diagrams(ed, [_SD_PLACE_ORDER, _SD_PAY_ORDER])
        ed.commit()
    finally:
        ed.close()
    errs = verify(path)
    if errs:
        raise AssertionError("synthetic fixture failed verify(): " + "; ".join(errs))


@pytest.fixture(scope="session")
def synthetic_vpp(tmp_path_factory):
    """Session-scoped, read-only synthetic .vpp project."""
    folder = tmp_path_factory.mktemp("synthetic_vpp")
    path = str(folder / "synthetic.vpp")
    _build_synthetic(path)
    return path


@pytest.fixture
def fixture_vpp(tmp_path, synthetic_vpp):
    """A fresh mutable copy of the synthetic project for one test."""
    path = tmp_path / "fixture.vpp"
    shutil.copyfile(synthetic_vpp, path)
    return str(path)


@pytest.fixture
def sample_vpp():
    """Optional real project from ``VPP_SAMPLE``; skips when it is unset or missing."""
    path = os.environ.get("VPP_SAMPLE")
    if not path or not os.path.exists(path):
        pytest.skip("VPP_SAMPLE not set")
    return path
