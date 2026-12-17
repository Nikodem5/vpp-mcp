"""Generalization between actors (not classifiers) must not break Model setup (no VPP_SAMPLE needed)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from vpp_mcp.notation import parse  # noqa: E402
from vpp_mcp.project import Project  # noqa: E402
from vpp_mcp.sequence import Model  # noqa: E402


class _Obj:
    def children(self):
        return []


class _Row:
    def __init__(self, i, name, obj=None):
        self.id, self.name, self.obj = i, name, obj if obj is not None else _Obj()


class _Proj:
    def __init__(self, rows, rels):
        self._rows, self._rels = rows, rels
        self.me = {r.id: r for r in rows}

    def classifiers(self):
        return self._rows

    def relationships(self):
        return self._rels

    def type_text(self, o, key='type'):
        if o.has(key + '_string'):
            return o.text(key + '_string')
        return 'void' if key == 'returnType' else ''

    find_class = Project.find_class


def test_actor_generalization_is_skipped_class_generalization_kept():
    rows = [_Row('1', 'Base'), _Row('2', 'Derived'), _Row('3', 'Iface')]
    rels = [{'kind': 'generalization', 'subclass': 'Actor3', 'superclass': 'Actor2'},
            {'kind': 'generalization', 'subclass': 'Derived', 'superclass': 'Actor2'},
            {'kind': 'generalization', 'subclass': 'Derived', 'superclass': 'Base'},
            {'kind': 'realization', 'class': 'Derived', 'interface': 'Iface'}]
    m = Model(_Proj(rows, rels))
    assert m.supers == {'2': ['1', '3']}


def _class_obj(op_name='foo', params=0):
    op = '{OP:"%s":Operation {\n\t\t\t_modelEditable=T;\n\t\t}}' % op_name
    if params:
        op = ('{OP:"%s":Operation {\n\t\t\tChild=(\n\t\t\t\t{P1:"m":Parameter {\n\t\t\t\t\t_modelEditable=T;\n\t\t\t\t}}\n'
              '\t\t\t);\n\t\t\t_modelEditable=T;\n\t\t}}' % op_name)
    return parse('C:"C":Class {\n\tChild=(\n\t\t%s\n\t);\n}' % op)


def test_diamond_inheritance_does_not_look_ambiguous():
    rows = [_Row('1', 'Base', _class_obj()),
            _Row('2', 'Left'),
            _Row('3', 'Right'),
            _Row('4', 'Diamond')]
    rels = [{'kind': 'generalization', 'subclass': 'Diamond', 'superclass': 'Left'},
            {'kind': 'generalization', 'subclass': 'Diamond', 'superclass': 'Right'},
            {'kind': 'generalization', 'subclass': 'Left', 'superclass': 'Base'},
            {'kind': 'generalization', 'subclass': 'Right', 'superclass': 'Base'}]
    m = Model(_Proj(rows, rels))
    owner, oid, sig = m.resolve('4', 'foo()')
    assert owner == '1' and oid == 'OP' and sig == 'foo()'


def test_resolve_counts_generic_commas_as_one_argument():
    rows = [_Row('1', 'A', _class_obj('setMap', params=1))]
    m = Model(_Proj(rows, []))
    owner, oid, sig = m.resolve('1', 'setMap(Map<String, List<Danie>>)')
    assert (owner, oid) == ('1', 'OP')
    assert sig == 'setMap(m)'
