"""An actor's signal in the middle of a call must not close open activations (no VPP_SAMPLE needed)."""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import vpp_mcp.sequence as seq  # noqa: E402
from vpp_mcp.notation import Raw, parse  # noqa: E402
from vpp_mcp.project import VppError  # noqa: E402
from vpp_mcp.render import _points  # noqa: E402
from vpp_mcp.render_seq import _message_info, _op_signature  # noqa: E402
from vpp_mcp.sequence import SD, convert_spec, message_kind  # noqa: E402


class StubModel:
    def class_id(self, name):
        return 'c_' + name

    def resolve(self, cls_id, text):
        return cls_id, 'op', text


SPEC = {"name": "T6", "participants": [{"actor": "Kierowca"}, {"name": "automat", "class": "AutomatPlatniczy"},
                                      {"name": "platnosc", "class": "PlatnoscKarta", "created": True},
                                      {"actor": "System płatności"}],
        "items": [{"type": "call", "from": "Kierowca", "to": "automat", "operation": "przyjmijOplate(bilet)"},
                  {"type": "create", "from": "automat", "to": "platnosc"},
                  {"type": "call", "from": "automat", "to": "platnosc", "operation": "zrealizuj(kwota)"},
                  {"type": "signal", "from": "platnosc", "to": "System płatności", "label": "autoryzuj(kwota)"},
                  {"type": "signal", "from": "System płatności", "to": "platnosc", "label": "potwierdzenie"},
                  {"type": "return", "from": "platnosc", "to": "automat", "label": "true"},
                  {"type": "return", "from": "automat", "to": "Kierowca", "label": "ok"}]}


class StubEd:
    def __init__(self):
        self.n = 0

    def new_id(self):
        self.n += 1
        return 'id%d' % self.n

    def ts(self):
        return 0


def test_actor_signal_keeps_activations(monkeypatch):
    monkeypatch.setattr(seq, '_ED', StubEd())
    sd = SD(StubModel(), convert_spec(SPEC), {"T6": "frame"}, "mc")
    sd.run()
    kinds = [m['kind'] for m in sd.msgs]
    assert kinds == ['call', 'create', 'call', 'sig', 'sig', 'ret', 'ret']
    assert sd.msgs[4]['fa'] is None and sd.msgs[5]['fa'] is not None


def _msg_def(extra=""):
    return parse('M:"alert":Message {\n\tsequenceNumber="1";\n' + extra + '}')


@pytest.mark.parametrize("extra,expected", [
    ("", "signal"),
    ('\tactionType={AT:"Send":ActionTypeSend {\n\t\t_modelEditable=T;\n\t}};\n', "signal"),
    ('\tactionType={AT:"Call":ActionTypeCall {\n\t\t_modelEditable=T;\n\t}};\n', "call"),
    ('\tactionType={AT:"Return":ActionTypeReturn {\n\t\t_modelEditable=T;\n\t}};\n', "return"),
    ('\ttype=2;\n', "create"),
    ('\ttype=3;\n', "self"),
])
def test_message_kind_and_render_message_info(extra, expected):
    o = _msg_def(extra)
    assert message_kind(o) == expected
    kind, label = _message_info(None, SimpleNamespace(obj=o, name=o.name))
    assert kind == expected
    assert label.startswith("1:")


def test_signal_message_written_as_send_action_type(monkeypatch):
    monkeypatch.setattr(seq, '_ED', StubEd())
    spec = {"name": "S", "participants": [{"actor": "A"}, {"name": "b", "class": "B"}],
            "items": [{"type": "call", "from": "A", "to": "b", "operation": "go()"},
                      {"type": "signal", "from": "b", "to": "A", "label": "ping"}]}
    sd = SD(StubModel(), convert_spec(spec), {"S": "frame"}, "mc")
    sd.run()
    sd.layout()
    me_rows, _, _, _ = sd.build(None)
    sig = next(r for r in me_rows if r[1] == 'Message' and '"Send":ActionTypeSend' in r[4])
    assert 'ping' in sig[4]


def _fake_project(message_extra=""):
    d_obj = parse('D:"SD":InteractionDiagram {\n\t_rootFrame=<F>;\n\tChild=(\n\t\t<D:S1>, \n\t\t<D:S2>\n\t);\n}')
    msg_obj = parse('M:"alert":Message {\n\tsequenceNumber="1";\n'
                    '\tfrom={FE:NULL:MessageEnd {\n\t\tEndModelElement=<F:LL1>;\n\t}};\n'
                    '\tto={TE:NULL:MessageEnd {\n\t\tEndModelElement=<F:LL2>;\n\t}};\n'
                    + message_extra + '}')
    d = SimpleNamespace(id='D', name='SD', obj=d_obj, model_type='InteractionDiagram')
    me = {}
    for i, mt, name, parent in (("F", "Frame", "SD", None),
                                 ("LL1", "InteractionLifeLine", "a", "F"),
                                 ("LL2", "InteractionLifeLine", "b", "F")):
        me[i] = SimpleNamespace(id=i, model_type=mt, name=name, parent=parent,
                                obj=parse('%s:NULL:%s {\n}' % (i, mt)))
    me["M"] = SimpleNamespace(id="M", model_type="Message", name="alert", parent="F", obj=msg_obj)
    de = {s: SimpleNamespace(id=s, model_type="InteractionLifeLine", model="LL" + s[-1],
                             obj=parse('%s:NULL:InteractionLifeLine {\n\tx=%d;\n}' % (s, 10 * int(s[-1]))))
          for s in ("S1", "S2")}

    class P:
        def __init__(self):
            self.dg = {"D": d}
            self.me, self.de = me, de

        def find_diagram(self, name, dtype=None):
            return d

        def geometry(self, sh):
            return (int(sh.obj.text("x") or 0), 0, 100, 200)

        def name_of(self, ref):
            return ref

    return P()


@pytest.mark.parametrize("extra", ["",
    '\tactionType={AT:"Send":ActionTypeSend {\n\t\t_modelEditable=T;\n\t}};\n'])
def test_describe_labels_signals(extra):
    info = seq.describe_sequence_diagram(_fake_project(extra), "SD")
    assert info["messages"] == ["1 [signal] a:? -> b:?: alert"]


def _op_project():
    cls_def = (
        'C:"Sample":Class {\n'
        '\tChild=(\n'
        '\t\t{OP1:"doIt":Operation {\n'
        '\t\t\treturnType_string="void";\n'
        '\t\t}}, \n'
        '\t\t{OP2:"doIt2":Operation {\n'
        '\t\t\t_modelEditable=T;\n'
        '\t\t}}, \n'
        '\t\t{OP3:"count":Operation {\n'
        '\t\t\treturnType_string="int";\n'
        '\t\t}}\n'
        '\t);\n'
        '}'
    )

    class P:
        def __init__(self):
            self.me = {"C": SimpleNamespace(obj=parse(cls_def), name="Sample")}

        def type_text(self, o, key="type"):
            if o.has(key + "_string"):
                return o.text(key + "_string")
            return "void" if key == "returnType" else ""

    return P()


def test_op_signature_omits_void_and_untyped_returns():
    p = _op_project()
    assert _op_signature(p, Raw("<C$OP1>")) == "doIt()"
    assert _op_signature(p, Raw("<C$OP2>")) == "doIt2()"
    assert _op_signature(p, Raw("<C$OP3>")) == "count() : int"
    assert _op_signature(p, Raw("<broken>")) is None


@pytest.mark.parametrize("spec", [
    {"name": "E", "participants": [], "items": []},
    {"name": "E", "participants": [{"actor": "A"}],
     "items": [{"type": "opt", "guard": "g", "items": []}]},
    {"name": "E", "participants": [{"actor": "A"}],
     "items": [{"type": "loop", "guard": "g", "items": []}]},
    {"name": "E", "participants": [{"actor": "A"}],
     "items": [{"type": "alt", "operands": [{"guard": "g", "items": []},
                                                 {"guard": "else", "items": []}]}]},
    {"name": "E", "participants": [{"actor": "A"}],
     "items": [{"type": "alt", "operands": [{"guard": "g", "items": []}]}]},
    {"name": "E", "participants": [{"actor": "A"}],
     "items": [{"type": "ref", "diagram": "X", "covers": []}]},
])
def test_convert_spec_rejects_empty_inputs(spec):
    with pytest.raises(VppError):
        convert_spec(spec)


@pytest.mark.parametrize("item", [
    {"type": "call", "from": "A", "to": "A", "operation": "f()"},
    {"type": "self", "on": "A", "operation": "f()"},
    {"type": "found", "to": "A", "operation": "f()"},
    {"type": "create", "from": "A", "to": "A"},
])
def test_actor_cannot_be_operation_target(monkeypatch, item):
    monkeypatch.setattr(seq, '_ED', StubEd())
    spec = {"name": "A", "participants": [{"actor": "A"}], "items": [item]}
    sd = SD(StubModel(), convert_spec(spec), {"A": "frame"}, "mc")
    with pytest.raises(VppError):
        sd.run()


def test_alt_restores_activation_stack(monkeypatch):
    monkeypatch.setattr(seq, '_ED', StubEd())
    spec = {"name": "T", "participants": [{"actor": "K"}, {"name": "a", "class": "A"},
                                          {"name": "b", "class": "B"}],
            "items": [
                {"type": "call", "from": "K", "to": "a", "operation": "f()"},
                {"type": "alt", "operands": [
                    {"guard": "g1", "items": [{"type": "return", "from": "a", "to": "K", "label": "x"}]},
                    {"guard": "else", "items": [{"type": "return", "from": "a", "to": "K", "label": "y"}]},
                ]},
                {"type": "call", "from": "a", "to": "b", "operation": "g()"},
            ]}
    sd = SD(StubModel(), convert_spec(spec), {"T": "frame"}, "mc")
    sd.run()
    assert sd.msgs[-1]["kind"] == "call"


def test_alt_create_state_does_not_leak_across_operands(monkeypatch):
    monkeypatch.setattr(seq, '_ED', StubEd())
    spec = {"name": "T", "participants": [{"actor": "K"}, {"name": "a", "class": "A"},
                                          {"name": "c", "class": "C", "created": True}],
            "items": [
                {"type": "call", "from": "K", "to": "a", "operation": "f()"},
                {"type": "alt", "operands": [
                    {"guard": "g1", "items": [{"type": "create", "from": "a", "to": "c"}]},
                    {"guard": "else", "items": [{"type": "call", "from": "c", "to": "a", "operation": "g()"}]},
                ]},
            ]}
    sd = SD(StubModel(), convert_spec(spec), {"T": "frame"}, "mc")
    with pytest.raises(VppError):
        sd.run()


def test_render_points_handles_float_and_missing_points():
    class P:
        def geometry(self, sh):
            return {"S1": (100, 100, 10, 10), "S2": (200, 200, 10, 10)}[sh]

    shapes = {"S1": "S1", "S2": "S2"}
    sh = SimpleNamespace(obj=parse('S:"c":Association {\n\t_fromShape=<D:S1>;\n\t_toShape=<D:S2>;\n'
                                  '\t_points="1.5,2.5;10.2,20.8;";\n}'))
    fid, tid, pts = _points(sh, shapes, P())
    assert (fid, tid) == ("S1", "S2")
    assert pts == [(101, 102), (210, 220)]
    missing = SimpleNamespace(obj=parse('S:"c":Association {\n\t_fromShape=<D:S1>;\n\t_toShape=<D:S2>;\n}'))
    assert _points(missing, shapes, P()) is None


def test_render_validates_scale_before_opening_file():
    from vpp_mcp.render import render_class_diagram
    from vpp_mcp.render_seq import render_sequence_diagram
    for fn in (render_class_diagram, render_sequence_diagram):
        with pytest.raises(VppError, match="scale"):
            fn("nie-ma-takiego-pliku.vpp", "d", "o.png", scale=0)
