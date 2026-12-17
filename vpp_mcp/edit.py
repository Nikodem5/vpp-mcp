"""Write access: class model and class diagram.

Every public method of :class:`Editor` changes parsed trees and writes the
changed rows back in one SQLite transaction (``commit`` / ``rollback``).
Formats follow the reference in vpp-zasady/01_model_klas.md.
"""
from __future__ import annotations

import random
import re
import time
from typing import Dict, List, Optional, Tuple

from .notation import Obj, Lst, Raw, At, parse, dump, ref, string
from .project import Project, Row, VppError, _walk_objs, ref_id

ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._"
PRIMITIVES = ("boolean", "byte", "char", "double", "float", "int", "long", "short", "void")

# ------------------------------------------------------------------ text parsing
_ATTR = re.compile(r"^\s*([+\-#~])?\s*([A-Za-z_ąćęłńóśźżĄĆĘŁŃÓŚŹŻ][\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ]*)\s*:\s*(.+?)\s*(?:\[\s*([0-9*.]+)\s*\])?\s*$")
_OP = re.compile(r"^\s*([+\-#~])?\s*([\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ]+)\s*\((.*)\)\s*(?::\s*(.+?))?\s*$")


def _check_visibility(vis: Optional[str], text: str) -> str:
    if vis in ("#", "~"):
        raise VppError(f"Widoczność {vis!r} w {text!r} nie jest obsługiwana: kod VP dla protected/package "
                       f"nie jest potwierdzony. Użyj '+' (publiczna) albo '-' (prywatna).")
    if vis not in (None, "+", "-"):
        raise VppError(f"Widoczność {vis!r} w {text!r} nie jest obsługiwana. Użyj '+' albo '-'.")
    return vis


def parse_attribute(text: str):
    m = _ATTR.match(text)
    if not m:
        raise VppError(f"Nie rozumiem atrybutu {text!r}. Oczekuję np. '-email : String' albo '-alergeny : String [0..*]'.")
    vis, name, typ, mult = m.groups()
    return {"vis": _check_visibility(vis, text) or "-", "name": name, "type": typ.strip(), "mult": mult}


def _split_params(s: str) -> List[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return [p.strip() for p in out if p.strip()]


def parse_operation(text: str):
    m = _OP.match(text)
    if not m:
        raise VppError(f"Nie rozumiem metody {text!r}. Oczekuję np. '+zaloguj(email : String, haslo : String) : boolean'.")
    vis, name, params, ret = m.groups()
    vis = _check_visibility(vis, text)
    ps = []
    for p in _split_params(params):
        if ":" not in p:
            raise VppError(f"Parametr {p!r} w {text!r} musi mieć typ, np. 'email : String'.")
        pn, pt = p.split(":", 1)
        ps.append((pn.strip(), pt.strip()))
    return {"vis": vis or "+", "name": name, "params": ps, "ret": ret.strip() if ret else None}


VIS_CODE = {"+": "71", "-": None}              # attributes: private = key absent
VIS_CODE_OP = {"+": "71", "-": "66"}          # operations: private = 66 (confirmed in VP 18.1)
STRUCTURAL_STEREOTYPES = ("interface", "enumeration")   # produced by kind=interface / enumeration, not set by the user


def _as_list(v) -> List[str]:
    if v is None:
        return []
    return [v] if isinstance(v, str) else [str(x) for x in v]


class Editor:
    def __init__(self, path: str, author: Optional[str] = None, seed: Optional[int] = None):
        self.p = Project(path, readonly=False)
        self.rng = random.Random(seed if seed is not None else time.time_ns())
        self.used = set(self.p.me) | set(self.p.dg) | set(self.p.de)
        maxts = 0
        for rows in (self.p.me, self.p.dg, self.p.de):
            for r in rows.values():
                for o in _walk_objs(r.obj):
                    self.used.add(o.id)
                    for k in ("pmLastModified", "lastModifiedTime", "pmCreateDateTime"):
                        t = o.text(k)
                        if t and t.isdigit():
                            maxts = max(maxts, int(t))
        self._now = max(int(time.time() * 1000), maxts + 1000)
        self._stem = "".join(self.rng.choice(ALPHA) for _ in range(9))
        self._ctr = 0
        self.author = author or self._guess_author()
        self.dirty_me: set = set()
        self.dirty_de: set = set()
        self.dirty_dg: set = set()
        self.dirty_info = False
        self.log: List[str] = []

    # ------------------------------------------------------------ infra
    def _guess_author(self) -> str:
        for r in self.p.me.values():
            a = r.obj.text("pmAuthor")
            if a:
                return a
        return "Claude"

    def new_id(self) -> str:
        while True:
            self._ctr += 1
            n = self._ctr
            sfx = ALPHA[(n // 4096) % 64] + ALPHA[(n // 64) % 64] + ALPHA[n % 64]
            i = "".join(self.rng.choice(ALPHA) for _ in range(4)) + self._stem[:9] + sfx
            if i not in self.used:
                self.used.add(i)
                return i

    def ts(self) -> int:
        self._now += 3
        return self._now

    def stamp(self, o: Obj):
        t = self.ts()
        if o.has("pmLastModified"):
            o.set("pmLastModified", Raw(f'"{t}"'))
        if o.has("lastModifiedTime"):
            o.set("lastModifiedTime", Raw(str(t)))

    def bookkeeping(self, extra: Optional[List[Tuple[str, Raw]]] = None) -> List[Tuple[str, object]]:
        t = self.ts()
        e = [("pmLastModified", Raw(f'"{t}"')), ("pmAuthor", string(self.author)),
             ("pmCreateDateTime", Raw(f'"{t}"')), ("_modelViews", Raw("NULL")),
             ("lastModifiedTime", Raw(str(t))), ("_modelEditable", Raw("T"))]
        return (extra or []) + e

    def touch(self, row: Row):
        self.stamp(row.obj)
        {"MODEL_ELEMENT": self.dirty_me, "DIAGRAM_ELEMENT": self.dirty_de, "DIAGRAM": self.dirty_dg}[row.table].add(row.id)

    def commit(self):
        c = self.p.conn
        now_s = self._now // 1000
        for i in self.dirty_me:
            r = self.p.me[i]
            exists = c.execute("select 1 from MODEL_ELEMENT where ID=?", (i,)).fetchone()
            if exists:
                c.execute("update MODEL_ELEMENT set DEFINITION=?, NAME=?, LAST_MOD_AT=?, PARENT_ID=? where ID=?",
                          (dump(r.obj).encode("utf-8"), r.name, now_s, r.parent, i))
            else:
                c.execute("insert into MODEL_ELEMENT (ID, USER_ID, USER_ID_PARENT, MODEL_TYPE, PARENT_ID, NAME, DEFINITION, MIRROR_SOURCE, AUTHOR, CREATE_AT, LAST_MOD_AT) values (?,?,?,?,?,?,?,?,?,?,?)",
                          (i, None, None, r.model_type, r.parent, r.name, dump(r.obj).encode("utf-8"), None, self.author, now_s, now_s))
        for i in self.dirty_de:
            r = self.p.de[i]
            if c.execute("select 1 from DIAGRAM_ELEMENT where ID=?", (i,)).fetchone():
                c.execute("update DIAGRAM_ELEMENT set DEFINITION=?, MODEL_ELEMENT_ID=?, PARENT_ID=? where ID=?",
                          (dump(r.obj).encode("utf-8"), r.model, r.parent, i))
            else:
                c.execute("insert into DIAGRAM_ELEMENT (ID, SHAPE_TYPE, DIAGRAM_ID, MODEL_ELEMENT_ID, COMPOSITE_MODEL_ELEMENT_ADDRESS, REF_MODEL_ELEMENT_ADDRESS, PARENT_ID, DEFINITION) values (?,?,?,?,?,?,?,?)",
                          (i, r.model_type, r.diagram, r.model, getattr(r, "composite", None), None, r.parent, dump(r.obj).encode("utf-8")))
        for i in self.dirty_dg:
            r = self.p.dg[i]
            if c.execute("select 1 from DIAGRAM where ID=?", (i,)).fetchone():
                c.execute("update DIAGRAM set DEFINITION=?, NAME=?, PARENT_MODEL_ID=? where ID=?",
                          (dump(r.obj).encode("utf-8"), r.name, r.parent, i))
            else:
                c.execute("insert into DIAGRAM (ID, DIAGRAM_TYPE, PARENT_MODEL_ID, NAME, DEFINITION) values (?,?,?,?,?)",
                          (i, r.model_type, r.parent, r.name, dump(r.obj).encode("utf-8")))
        if self.dirty_info:
            c.execute("update PROJECT_INFO set ROOT_MODEL_ELEMENTS_DEFINITION=?, DIAGRAMS_DEFINITION=?",
                      (dump(self.p.root_list), dump(self.p.diagram_list)))
        c.commit()
        self.dirty_me.clear(); self.dirty_de.clear(); self.dirty_dg.clear(); self.dirty_info = False

    def rollback(self):
        self.p.conn.rollback()
        self.p.reload()
        self.dirty_me.clear(); self.dirty_de.clear(); self.dirty_dg.clear(); self.dirty_info = False

    def close(self):
        self.p.close()

    # ------------------------------------------------------------ new rows
    def add_me(self, obj: Obj, mtype: str, parent: Optional[str], name: Optional[str]) -> Row:
        r = Row("MODEL_ELEMENT", obj.id, obj, mtype, parent, name)
        self.p.me[obj.id] = r
        self.dirty_me.add(obj.id)
        return r

    def add_de(self, obj: Obj, shape_type: str, diagram: str, model: Optional[str], parent: Optional[str] = None) -> Row:
        r = Row("DIAGRAM_ELEMENT", obj.id, obj, shape_type, parent, None, diagram, model)
        self.p.de[obj.id] = r
        self.dirty_de.add(obj.id)
        return r

    def append_root(self, mid: str):
        _append_ref(self.p.root_list, "Child", mid)
        self.dirty_info = True

    def append_diagram_root(self, did: str):
        _append_ref(self.p.diagram_list, "Child", did)
        self.dirty_info = True

    # ------------------------------------------------------------ Model folders (Model Explorer)
    def model_path(self, mid: str) -> str:
        """``root:...:mid`` path of a Model, as VP writes it in references."""
        ids = []
        while mid:
            ids.append(mid)
            mid = self.p.me[mid].parent
        return ":".join(reversed(ids))

    def _new_model(self, name: str, parent: Optional[str]) -> Row:
        mid = self.new_id()
        t = self.ts()
        o = Obj(mid, name, "Model", [("pmLastModified", Raw(f'"{t}"')), ("pmAuthor", string(self.author)),
                                     ("pmCreateDateTime", Raw(f'"{t}"')), ("_modelViews", Raw("NULL")),
                                     ("_modelEditable", Raw("T"))])
        row = self.add_me(o, "Model", parent, name)
        if parent is None:
            self.append_root(mid)
        else:
            self.add_model_child(self.p.me[parent], f"{self.model_path(parent)}:{mid}")
        return row

    def add_model_child(self, model: Row, path: str):
        """Append a path reference to a Model's ``Child`` (VP writes it before ``pmCreateDateTime``)."""
        if not isinstance(model.obj.get("Child"), Lst):
            model.obj.set("Child", Lst([]), before="pmCreateDateTime")
        model.obj.get("Child").items.append(ref(path))
        self.touch(model)

    def resolve_folder(self, name: str) -> Row:
        """The Model (folder in the Model Explorer) called ``name``; created at top level when missing.
        A name that exists several times needs a path ``Parent/Child``; missing path segments are created."""
        name = (name or "").strip()
        segs = [s.strip() for s in name.split("/") if s.strip()]
        if not name or not segs:
            raise VppError("Nazwa folderu (Model) nie może być pusta.")
        models = self.p.by_type("Model")

        def pick(cands: List[Row], what: str) -> Optional[Row]:
            if len(cands) > 1:
                raise VppError(f"Folder {what!r} jest niejednoznaczny ({len(cands)} Modele o tej nazwie). "
                               f"Podaj ścieżkę, np. 'Nadrzędny/{what.split('/')[-1]}'.")
            return cands[0] if cands else None

        hit = pick([m for m in models if m.name == name], name)
        if hit or "/" not in name:
            return hit or self._new_model(name, None)
        cur = None
        for seg in segs:
            nxt = pick([m for m in models if m.name == seg and m.parent == (cur.id if cur else None)], name)
            cur = nxt or self._new_model(seg, cur.id if cur else None)
            models = self.p.by_type("Model")
        return cur

    def place_diagram(self, did: str, folder: Row):
        """Put an existing top-level diagram into a Model: PARENT_MODEL_ID, ``parentModel`` in the diagram and
        the id in the Model's ``_subDiagrams`` (the diagram stays in rootDiagrams too)."""
        d = self.p.dg[did]
        d.parent = folder.id
        d.obj.set("parentModel", ref(self.model_path(folder.id)), before="diagramPreviewData_id")
        if not isinstance(folder.obj.get("_subDiagrams"), Lst):
            folder.obj.set("_subDiagrams", Lst([]), before="pmLastModified")
        folder.obj.get("_subDiagrams").items.append(Raw(f'"{did}"'))   # quoted ids, unlike Child refs
        self.touch(folder)
        self.dirty_dg.add(did)

    def append_to_diagram(self, did: str, de_id: str, sort_list: bool = False):
        d = self.p.dg[did]
        _append_ref(d.obj, "Child", f"{did}:{de_id}")
        if sort_list:
            v = d.obj.get("customizedSortDiagramElementIds")
            if isinstance(v, Lst):
                v.items.append(Raw(f'"{de_id}"'))
        self.dirty_dg.add(did)

    def model_view(self, diagram: str, view: str) -> Obj:
        return Obj(self.new_id(), "View", "ModelView", [("container", ref(diagram)), ("view", Raw(f'"{view}"'))], '"View"')

    def link_view(self, model_row: Row, diagram: str, view: str):
        o = model_row.obj
        if not o.has("_masterViewId"):
            o.set("_masterViewId", Raw(f'"{view}"'), before="pmAuthor")
        mv = o.get("_modelViews")
        if not isinstance(mv, Lst):
            o.set("_modelViews", Lst([self.model_view(diagram, view)]))
        else:
            mv.items.append(self.model_view(diagram, view))
        self.touch(model_row)

    # ------------------------------------------------------------ types
    def type_entries(self, typ: str, key: str = "type") -> List[Tuple[str, object]]:
        """Entries for a type, e.g. ``int`` -> type=<int id>; ``List<Danie>`` -> templateTypeBindInfo."""
        typ = typ.strip()
        m = re.match(r"^([\w.]+)\s*<(.+)>$", typ)
        if m:
            base, args = m.group(1), _split_params(m.group(2))
            dets = []
            t = self.ts()
            for a in args:
                arg_ent = self.type_entries(a, "bindedType")
                arg = Obj(self.new_id(), "", "TemplateTypeBindInfo",
                          [("typeModifier", Raw("NULL"))] + arg_ent +
                          [("pmAuthor", string(self.author)), ("pmCreateDateTime", Raw(f'"{t}"')),
                           ("_modelViews", Raw("NULL")), ("lastModifiedTime", Raw(str(t))), ("_modelEditable", Raw("T"))], '""')
                dets.append(Obj(self.new_id(), "", "TemplateTypeBindDetails",
                                [("pmAuthor", string(self.author)), ("pmCreateDateTime", Raw(f'"{t}"')),
                                 ("_modelViews", Raw("NULL")), ("arguments", arg), ("lastModifiedTime", Raw(str(t))),
                                 ("_modelEditable", Raw("T"))], '""'))
            tb = Obj(self.new_id(), "", "TemplateTypeBindInfo",
                     [("bindedType_string", string(base)), ("details", Lst(dets)), ("pmAuthor", string(self.author)),
                      ("pmCreateDateTime", Raw(f'"{t}"')), ("_modelViews", Raw("NULL")),
                      ("lastModifiedTime", Raw(str(t))), ("_modelEditable", Raw("T"))], '""')
            return [(key + "_string", string(base))] + [("templateTypeBindInfo", tb)]
        if typ in PRIMITIVES:
            did = self.p.datatype_id(typ)
            if did:
                return [(key, ref(did))]
        try:
            c = self.p.find_class(typ)
            if c.name == typ:
                return [(key, ref(c.id))]
        except VppError:
            pass
        return [(key + "_string", string(typ))]

    # ------------------------------------------------------------ members
    def _attribute_obj(self, a: dict, static=False) -> Obj:
        ent: List[Tuple[str, object]] = []
        if VIS_CODE.get(a["vis"]):
            ent.append(("visibility", Raw(VIS_CODE[a["vis"]])))
        ent += self.type_entries(a["type"])
        ent += self.bookkeeping()
        if a.get("mult"):
            ent.insert(len(ent) - 1, ("multiplicity", string(a["mult"])))
        if static:
            ent.insert(len(ent) - 1, ("scope", Raw("65")))
        return Obj(self.new_id(), a["name"], "Attribute", ent)

    def _param_obj(self, name: str, typ: str) -> Obj:
        return Obj(self.new_id(), name, "Parameter", self.type_entries(typ) + self.bookkeeping())

    def _operation_obj(self, op: dict, owner: str, static=False, abstract=False, oid: Optional[str] = None) -> Obj:
        t = self.ts()
        ent: List[Tuple[str, object]] = []
        code = VIS_CODE_OP.get(op["vis"])
        if code:
            ent.append(("visibility", Raw(code)))
        ent += [("_modelEditable", Raw("T")), ("pmAuthor", string(self.author)), ("lastModifiedTime", Raw(str(t))),
                ("pmCreateDateTime", Raw(f'"{t}"')), ("_modelViews", Raw("NULL"))]
        is_ctor = op["name"] == owner and not op["ret"]
        if not is_ctor:
            ent += self.type_entries(op["ret"] or "void", "returnType")
        if static:
            ent.append(("scope", Raw("65")))
        if abstract:
            ent.append(("abstract", Raw("T")))
        if op["params"]:
            ent.append(("Child", Lst([self._param_obj(n, ty) for n, ty in op["params"]])))
        ent.append(("pmLastModified", Raw(f'"{t}"')))
        return Obj(oid or self.new_id(), op["name"], "Operation", ent)

    def _children(self, row: Row) -> Lst:
        v = row.obj.get("Child")
        if not isinstance(v, Lst):
            v = Lst([])
            row.obj.set("Child", v, before="pmLastModified" if row.obj.has("pmLastModified") else None)
        return v

    def _member(self, cls: Row, name: str, mtype: Optional[str] = None) -> Obj:
        hits = [m for m in cls.obj.children() if m.name == name and (mtype is None or m.type == mtype)]
        if not hits:
            raise VppError(f"Klasa {cls.name} nie ma składowej {name!r}. Ma: {', '.join(m.name for m in cls.obj.children())}")
        if len(hits) > 1:
            raise VppError(f"Klasa {cls.name} ma {len(hits)} składowe o nazwie {name!r} (przeciążenie). Usuń/zmień ręcznie w VP.")
        return hits[0]

    def add_attribute(self, cls_name: str, text: str, static=False) -> str:
        cls = self.p.find_class(cls_name)
        a = parse_attribute(text)
        if any(m.name == a["name"] and m.type == "Attribute" for m in cls.obj.children()):
            raise VppError(f"{cls.name} ma już atrybut {a['name']}.")
        kids = self._children(cls)
        # attributes go before the first operation, like VP lists them
        idx = next((i for i, m in enumerate(kids.items) if isinstance(m, Obj) and m.type == "Operation"), len(kids.items))
        kids.items.insert(idx, self._attribute_obj(a, static))
        self.touch(cls)
        self._grow(cls, 1)
        return f"{cls.name}: dodano atrybut {text.strip()}" + (" {static}" if static else "")

    def add_operation(self, cls_name: str, text: str, static=False, abstract=False) -> str:
        cls = self.p.find_class(cls_name)
        op = parse_operation(text)
        self._children(cls).items.append(self._operation_obj(op, cls.name, static, abstract))
        self.touch(cls)
        self._grow(cls, 1, text)
        return f"{cls.name}: dodano metodę {text.strip()}" + (" {static}" if static else "") + (" {abstract}" if abstract else "")

    def change_operation(self, cls_name: str, old_name: str, new_text: str, static: Optional[bool] = None,
                         abstract: Optional[bool] = None) -> str:
        cls = self.p.find_class(cls_name)
        old = self._member(cls, old_name, "Operation")
        op = parse_operation(new_text)
        st = old.text("scope") == "65" if static is None else static
        ab = old.text("abstract") == "T" if abstract is None else abstract
        new = self._operation_obj(op, cls.name, st, ab, oid=old.id)   # keep the id: messages stay bound
        kids = cls.obj.get("Child")
        kids.items[kids.items.index(old)] = new
        self.touch(cls)
        self._grow(cls, 0, new_text)
        return f"{cls.name}: {old_name}(...) zmienione na {new_text.strip()}"

    def change_attribute(self, cls_name: str, old_name: str, new_text: str, static: Optional[bool] = None) -> str:
        cls = self.p.find_class(cls_name)
        old = self._member(cls, old_name, "Attribute")
        a = parse_attribute(new_text)
        st = old.text("scope") == "65" if static is None else static
        new = self._attribute_obj(a, st)
        new.id = old.id
        kids = cls.obj.get("Child")
        kids.items[kids.items.index(old)] = new
        self.touch(cls)
        self._grow(cls, 0, new_text)
        return f"{cls.name}: atrybut {old_name} zmieniony na {new_text.strip()}"

    def remove_member(self, cls_name: str, name: str) -> str:
        cls = self.p.find_class(cls_name)
        m = self._member(cls, name)
        users = self._references_to(f"{cls.id}${m.id}")
        if users:
            raise VppError(f"Nie usuwam {cls.name}.{name}: używają jej {len(users)} elementy (np. komunikaty na diagramach sekwencji: "
                           f"{', '.join(sorted(users)[:5])}). Najpierw zmień lub usuń te komunikaty.")
        kids = cls.obj.get("Child")
        kids.items.remove(m)
        if not kids.items:
            cls.obj.remove("Child")
        self.touch(cls)
        self._grow(cls, -1)
        return f"{cls.name}: usunięto {m.type.lower()} {name}"

    def add_literal(self, enum_name: str, literal: str) -> str:
        cls = self.p.find_class(enum_name)
        lit = Obj(self.new_id(), literal, "EnumerationLiteral",
                  self.bookkeeping()[:4] + [("classifiers", Lst([ref(cls.id)]))] + self.bookkeeping()[4:])
        self._children(cls).items.append(lit)
        self.touch(cls)
        self._grow(cls, 1)
        return f"{cls.name}: dodano wartość {literal}"

    def _references_to(self, target: str) -> List[str]:
        out = []
        needle = target.split("$")
        for r in self.p.me.values():
            s = dump(r.obj)
            if target in s and r.id != needle[0]:
                out.append(r.name or r.model_type)
        return out

    # ------------------------------------------------------------ shapes
    def _grow(self, cls: Row, lines: int, text: Optional[str] = None):
        """Classes don't auto-fit in VP projects with autoFitShapesSize=F, so resize ourselves."""
        for d in self.p.class_diagrams():
            sh = self.p.shape_of(cls.id, d.id)
            if not sh:
                continue
            x, y, w, h = self.p.geometry(sh)
            h2 = max(40, h + 15 * lines)
            w2 = max(w, _text_width(text) if text else w)
            self._set_geom(sh, w=w2, h=h2)
            if lines < 0:               # shrinking leaves line ends floating; growing hides them under the box
                self._reroute(d.id, sh.id)

    def _set_geom(self, sh: Row, x=None, y=None, w=None, h=None):
        o = sh.obj
        for k, v in (("x", x), ("y", y), ("width", w), ("height", h)):
            if v is not None:
                o.set(k, Raw(str(int(v))))
        if w is not None:
            cap = o.get("_captionUIModel")
            if isinstance(cap, Lst):
                for it in cap.items:
                    if isinstance(it, At) and it.key == "width":
                        it.value = Raw(str(int(w)))
        self.dirty_de.add(sh.id)

    def _set_caption_height(self, sh: Row, h: int):
        cap = sh.obj.get("_captionUIModel")
        if isinstance(cap, Lst):
            for it in cap.items:
                if isinstance(it, At) and it.key == "height":
                    it.value = Raw(str(int(h)))
        self.dirty_de.add(sh.id)

    def _overlap_warning(self, diagram: str, shape_id: str) -> str:
        x, y, w, h = self.p.geometry(self.p.de[shape_id])
        hits = []
        for r in self.p.shapes_on(diagram):
            if r.id == shape_id or r.parent is not None or r.model_type != "Class":
                continue
            a, b, c, d = self.p.geometry(r)
            if x < a + c and a < x + w and y < b + d and b < y + h:
                hits.append(self.p.me[r.model].name if r.model in self.p.me else r.id)
        if not hits:
            return ""
        return (f" UWAGA: nachodzi na {', '.join(hits)}. Przesuń (move_class) albo podaj inne x, y; "
                f"bez x, y klasa trafia w wolne miejsce pod diagramem.")

    def fit_class(self, cls_name: str, diagram: Optional[str] = None) -> str:
        cls = self.p.find_class(cls_name)
        d = self.p.find_diagram(diagram, "ClassDiagram") if diagram else self._default_class_diagram()
        sh = self.p.shape_of(cls.id, d.id)
        if not sh:
            raise VppError(f"{cls.name} nie jest narysowana na diagramie {d.name}.")
        w, h = self._size_for(cls)
        self._set_geom(sh, w=w, h=h)
        self._reroute(d.id, sh.id)
        return f"{cls.name}: rozmiar {w}x{h}"

    def _size_for(self, cls: Row) -> Tuple[int, int]:
        lines = self.p.member_lines(cls)
        texts = [x["text"] for x in lines["attributes"]] + [x["text"] for x in lines["operations"]] + lines["literals"]
        n = len(texts)
        sts = self.p.stereotype_names(cls.obj)
        st = 15 * len(sts)
        sep = 6 if lines["attributes"] and lines["operations"] else 0
        h = 30 + st + 15 * n + sep
        w = max([_text_width(t) for t in texts] + [_text_width(cls.name or "") + 20, 97]
                + [_text_width("«" + s + "»") for s in sts])
        return int(w), int(max(h, 40))

    def move_class(self, cls_name: str, x: int, y: int, diagram: Optional[str] = None) -> str:
        cls = self.p.find_class(cls_name)
        d = self.p.find_diagram(diagram, "ClassDiagram") if diagram else self._default_class_diagram()
        sh = self.p.shape_of(cls.id, d.id)
        if not sh:
            raise VppError(f"{cls.name} nie jest narysowana na diagramie {d.name}.")
        self._set_geom(sh, x=x, y=y)
        self._reroute(d.id, sh.id)
        return f"{cls.name}: przesunięta na ({x}, {y}). Linie relacji przeliczone." + self._overlap_warning(d.id, sh.id)

    def auto_layout(self, diagram: Optional[str] = None, classes: Optional[List[str]] = None, steps: int = 14000,
                    seed: int = 7, route: bool = True) -> str:
        """Rearranges class shapes so that relationship lines (VP draws them between shape centres) do not run through
        other classes or cross each other, related classes are close and the picture is compact. ``classes``: only
        these are moved, the others stay where they are (useful for placing new classes into an existing layout)."""
        from . import layout as L
        d = self.p.find_diagram(diagram, "ClassDiagram") if diagram else self._default_class_diagram()
        shapes = self._class_shapes(d.id)
        if not shapes:
            return f"Diagram {d.name}: brak klas."
        index = {s.id: i for i, s in enumerate(shapes)}
        boxes = [tuple(self.p.geometry(s)) for s in shapes]
        edges = []
        for _s, fa, fb in self._connector_rows(d.id):
            if fa in index and fb in index and fa != fb and (index[fa], index[fb]) not in edges and (index[fb], index[fa]) not in edges:
                edges.append((index[fa], index[fb]))
        movable = None
        if classes:
            names = {self.p.find_class(c).id for c in classes}
            movable = {i for i, s in enumerate(shapes) if s.model in names}
        before = L.evaluate(boxes, edges)
        pos = L.auto_layout(boxes, edges, movable, steps=steps, seed=seed)
        moved = 0
        for i, s in enumerate(shapes):
            if (int(boxes[i][0]), int(boxes[i][1])) != pos[i]:
                self._set_geom(s, x=pos[i][0], y=pos[i][1])
                moved += 1
        for s in shapes:
            self._reroute(d.id, s.id)
        after = L.evaluate([(pos[i][0], pos[i][1], boxes[i][2], boxes[i][3]) for i in range(len(shapes))], edges)
        fmt = lambda e: ", ".join(f"{k} {v}" for k, v in e.items())
        msg = (f"Diagram {d.name}: przeliczono układ {len(shapes)} klas ({moved} przesunięto, {len(edges)} relacji). "
               f"Przed: {fmt(before)}. Po: {fmt(after)}.")
        if route:
            msg += " " + self.auto_route(d.name)
        return msg

    def auto_route(self, diagram: Optional[str] = None) -> str:
        """Replaces the straight centre-to-centre connectors of a class diagram by orthogonal polylines (bend points,
        ``connectorStyle=0``) that run around the classes, leave and enter the boxes perpendicularly, are spread along
        the box sides and do not overlap; association multiplicities/roles get label rectangles next to the line ends."""
        from . import layout as L
        d = self.p.find_diagram(diagram, "ClassDiagram") if diagram else self._default_class_diagram()
        shapes = self._class_shapes(d.id)
        index = {s.id: i for i, s in enumerate(shapes)}
        boxes = [tuple(self.p.geometry(s)) for s in shapes]
        conns = []
        for s, fa, fb in self._connector_rows(d.id):
            if fa in index and fb in index and fa != fb:
                conns.append((s, index[fa], index[fb]))
        if not conns:
            return f"Diagram {d.name}: brak linii do poprowadzenia."
        routes = L.route_edges(boxes, [(i, j) for _, i, j in conns])
        straight = 0
        for (s, i, j), rt in zip(conns, routes):
            if rt.get("straight"):
                straight += 1
                self._reset_connector(s)
                continue
            self._write_route(s, boxes[i], boxes[j], rt)
        bends = sum(max(0, len(rt["points"]) - 2) for rt in routes if not rt.get("straight"))
        return (f"Diagram {d.name}: poprowadzono {len(conns) - straight} z {len(conns)} linii ortogonalnie ({bends} zgięć)"
                + (f", {straight} zostało prostych (brak trasy)." if straight else "."))

    def _write_route(self, s: Row, bf, bt, rt: dict):
        o = s.obj
        pts = rt["points"]
        rel = [(x - bf[0], y - bf[1]) for x, y in pts]                     # relative to the from-shape
        stored = rel[:-1] + [(pts[-1][0] - bt[0], pts[-1][1] - bt[1])]       # last point: relative to the to-shape
        o.set("_points", Raw('"' + "".join("%d,%d;" % q for q in stored) + '"'))
        xs, ys = [q[0] for q in rel], [q[1] for q in rel]
        for k, v in (("x", min(xs) - 50), ("y", min(ys) - 50), ("width", max(xs) - min(xs) + 100),
                     ("height", max(ys) - min(ys) + 100)):
            o.set(k, Raw(str(v)))
        o.set("connectorStyle", Raw("0"))
        _clear_end_labels(o)
        seg = max(zip(rel, rel[1:]), key=lambda ab: abs(ab[0][0] - ab[1][0]) + abs(ab[0][1] - ab[1][1]))
        mid = ((seg[0][0] + seg[1][0]) // 2, (seg[0][1] + seg[1][1]) // 2)
        r_model = self.p.me.get(s.model) if s.model else None
        st = self.p.stereotype_names(r_model.obj) if r_model is not None else []
        if st:
            w, h = _cap_w(st[0]), 15
            cx, cy = mid
            if seg[0][1] == seg[1][1]:                        # horizontal segment: put the caption just above the line
                cy -= 14
            _set_caption(o, (cx, cy), rel[0], w, h)
        else:
            _set_caption(o, mid, rel[0])
        if s.model_type == "Association" and s.model in self.p.me:
            r = self.p.me[s.model]
            a, b = r.obj.get("from"), r.obj.get("to")
            if isinstance(a, Obj) and isinstance(b, Obj):
                ea, eb = self.p._end(a), self.p._end(b)
                deco = {"A": ea["aggregation"] in ("66", "67") or eb["navigable"] == "2",     # diamond / arrowhead at that end
                        "B": eb["aggregation"] in ("66", "67") or ea["navigable"] == "2"}
                for tag, end, pt, nrm in (("A", ea, rel[0], rt["n0"]), ("B", eb, rel[-1], rt["n1"])):
                    self._place_labels(o, tag, end, pt, nrm, deco[tag])
        self.dirty_de.add(s.id)

    def _place_labels(self, o: Obj, tag: str, end: dict, pt, nrm, deco: bool = False):
        """Multiplicity / role label rectangles (offsets from the line end ``pt``; the text is centred in the rectangle)."""
        items = []
        if end.get("multiplicity"):
            items.append(("Multiplicity", end["multiplicity"], 40, 40, 0))
        if end.get("role"):
            items.append(("Role", end["role"], 48, 48, 1))
        for kind, txt, mw, mh, slot in items:
            tw = int(len(txt) * 6.1) + 4
            w, h = max(mw, tw + 10), mh
            if nrm[0] != 0:                                    # line leaves horizontally: multiplicity above, role below
                cx, cy = nrm[0] * (tw // 2 + (24 if deco else 20)), (-14 if slot == 0 else 12)
            else:                                              # line leaves vertically: multiplicity right, role left
                cx, cy = ((tw // 2 + 8) if slot == 0 else -(tw // 2 + 8)), nrm[1] * (27 if deco else 17)
            o.set(f"has{kind}{tag}Shape", Raw("T"))
            o.set(f"{kind[0].lower()}{kind[1:]}{tag}Rectangle",
                  Lst([Raw(str(v)) for v in (int(cx - w / 2), int(cy - h / 2), w, h)]))

    def _class_shapes(self, diagram: str) -> List[Row]:
        return [r for r in self.p.shapes_on(diagram) if r.model_type == "Class" and r.parent is None]

    def _connector_rows(self, diagram: str) -> List[Tuple[Row, str, str]]:
        """All connectors on a diagram as ``(shape_row, from_shape_id, to_shape_id)``."""
        out: List[Tuple[Row, str, str]] = []
        for s in self.p.shapes_on(diagram):
            if s.model_type == "Class" or s.parent is not None:
                continue
            f, t = s.obj.get("_fromShape"), s.obj.get("_toShape")
            if not (isinstance(f, Raw) and isinstance(t, Raw)):
                continue
            out.append((s, ref_id(f.text), ref_id(t.text)))
        return out

    def _add_class_shape(self, d: Row, cls: Row, x: int, y: int, w: int, h: int,
                         vid: Optional[str] = None) -> Row:
        """Create the Class shape of ``cls`` on ``d`` at (x, y) with size (w, h) and wire it into the diagram."""
        vid = vid or self.new_id()
        sh = self._template_class_shape(d.id)
        sh.id = vid
        sh.name, sh.name_raw = cls.name, None
        sh.set("metaModelElement", ref(cls.id))
        self.add_de(sh, "Class", d.id, cls.id)
        self._set_geom(self.p.de[vid], x=x, y=y, w=w, h=h)
        self._set_caption_height(self.p.de[vid], 15 + 15 * len(self.p.stereotype_names(cls.obj)))
        self.append_to_diagram(d.id, vid)
        return self.p.de[vid]

    def _default_class_diagram(self) -> Row:
        """The only class diagram, or the main one (most class shapes) when there are fragment diagrams too."""
        ds = self.p.class_diagrams()
        if not ds:
            raise VppError("W projekcie nie ma diagramu klas.")
        if len(ds) == 1:
            return ds[0]
        counts = {d.id: len(self._class_shapes(d.id)) for d in ds}
        best = max(counts.values())
        top = [d for d in ds if counts[d.id] == best]
        if len(top) > 1:
            raise VppError("W projekcie jest kilka równorzędnych diagramów klas, podaj nazwę (pole diagram): "
                           + ", ".join(d.name for d in ds))
        return top[0]

    def _template_class_shape(self, diagram: str) -> Obj:
        src = None
        for r in self._class_shapes(diagram):
            src = r
            break
        if src is None:
            for d in self.p.class_diagrams():            # an empty diagram: borrow the style of any other class diagram
                for r in self._class_shapes(d.id):
                    src = r
                    break
                if src is not None:
                    break
        o = parse(dump(src.obj)) if src is not None else parse(_CLASS_SHAPE_TEMPLATE)
        self._sanitize_shape_copy(o)
        return o

    def _sanitize_shape_copy(self, o: Obj):
        """Make a copied Class shape safe to reuse for another class: fresh nested IDs, no source links or
        per-instance display flags. Geometry and caption sizes are overwritten by ``_add_class_shape``."""
        for k in ("interfaceBall", "metaModelElement", "_parent", "x", "y", "width", "height",
                  "captionWidth", "captionHeight"):
            if o.has(k):
                o.remove(k)
        cap = o.get("_captionUIModel")
        if isinstance(cap, Lst):
            for it in cap.items:
                if isinstance(it, At) and it.key in ("width", "height"):
                    it.value = Raw("0")

        def fresh_ids(v):
            if isinstance(v, Obj):
                v.id = self.new_id()
                for _, x in v.entries:
                    fresh_ids(x)
            elif isinstance(v, Lst):
                for it in v.items:
                    fresh_ids(it.value if isinstance(it, At) else it)

        for _, v in o.entries:
            fresh_ids(v)

    def _free_spot(self, diagram: str, w: int, h: int, near: Optional[Row] = None) -> Tuple[int, int]:
        """A position for a new w x h shape: next to the ``near`` shape when given, else below everything."""
        boxes = [self.p.geometry(r) for r in self._class_shapes(diagram)]
        if not boxes:
            return 40, 40
        m = 30

        def free(x, y):
            return x >= 0 and y >= 0 and all(not (x - m < a + c and a < x + w + m and y - m < b + d and b < y + h + m)
                                              for a, b, c, d in boxes)
        if near is not None:
            nx, ny, nw, nh = self.p.geometry(near)
            for dist in range(60, 1000, 40):
                cands = [(nx + nw + dist, ny + dy) for dy in range(0, 321, 40)]
                cands += [(nx + nw + dist, ny - dy) for dy in range(40, 321, 40)]
                cands += [(nx + dx, ny + nh + dist) for dx in range(0, 481, 40)]
                cands += [(nx - w - dist, ny + dy) for dy in range(0, 321, 40)]
                cands += [(nx + dx, ny - h - dist) for dx in range(0, 481, 40)]
                for cx, cy in cands:
                    if free(cx, cy):
                        return cx, cy
        maxy = max(b[1] + b[3] for b in boxes)
        return 40, maxy + 60

    def _stereotype(self, name: str, base: str) -> str:
        for r in self.p.by_type("Stereotype"):
            if (r.name or "").lower() == name.lower() and (r.obj.text("baseType") or "") == base:
                return r.id
        sid = self.new_id()
        o = Obj(sid, name, "Stereotype", self.bookkeeping()[:4] + [("baseType", string(base))] + self.bookkeeping()[4:])
        self.add_me(o, "Stereotype", None, name)
        self.append_root(sid)
        return sid

    # ------------------------------------------------------------ stereotypes
    def _stereo_refs(self, kind: str, names: Optional[List[str]]) -> List[Raw]:
        refs = []
        if kind == "interface":
            refs.append(ref(self._stereotype("Interface", "Class")))
        if kind in ("enumeration", "enum"):
            refs.append(ref(self._stereotype("enumeration", "Class")))
        for n in _as_list(names):
            refs.append(ref(self._stereotype(n, "Class")))
        return refs

    def set_stereotype(self, cls_name: str, stereotypes=None, append: bool = False) -> str:
        """Set the user stereotypes of a class (e.g. «Singleton»). The structural ones (Interface, enumeration)
        are kept. ``None`` or an empty list removes the user stereotypes. With ``append=True`` existing user
        stereotypes are kept and the given ones are added (no duplicates). Shapes on every diagram are resized."""
        cls = self.p.find_class(cls_name)
        names = _as_list(stereotypes)
        before = len(self.p.stereotype_names(cls.obj))
        kept_refs: List[str] = []
        have: set = set()
        for r in cls.obj.refs("stereotypes"):
            row = self.p.me.get(ref_id(r))
            if row is None:
                continue
            low = (row.name or "").lower()
            if low in STRUCTURAL_STEREOTYPES or append:
                kept_refs.append(r)
                have.add(low)
        new = [ref(r) for r in kept_refs]
        for n in names:
            low = n.lower()
            if low in have:
                continue
            new.append(ref(self._stereotype(n, "Class")))
            have.add(low)
        if new:
            if cls.obj.has("stereotypes"):
                cls.obj.set("stereotypes", Lst(new))
            else:
                cls.obj.entries.insert(0, ("stereotypes", Lst(new)))
        else:
            cls.obj.remove("stereotypes")
        self.touch(cls)
        delta = len(new) - before
        all_names = self.p.stereotype_names(cls.obj)
        for d in self.p.class_diagrams():
            sh = self.p.shape_of(cls.id, d.id)
            if sh:
                x, y, w, h = self.p.geometry(sh)
                w2 = max([w] + [_text_width("«" + n + "»") for n in all_names])
                self._set_geom(sh, w=w2, h=max(40, h + 15 * delta))
                self._set_caption_height(sh, 15 + 15 * len(new))
                if delta < 0:
                    self._reroute(d.id, sh.id)
        shown = ", ".join("«" + n + "»" for n in names)
        if names:
            return f"{cls.name}: stereotyp {shown}"
        return f"{cls.name}: usunięto stereotypy" if not append else f"{cls.name}: stereotypy bez zmian"

    def add_stereotype(self, cls_name: str, stereotype) -> str:
        """Add stereotype(s) to a class without removing the ones it already has."""
        return self.set_stereotype(cls_name, stereotype, append=True)

    def add_class(self, name: str, kind: str = "class", attributes: Optional[List[str]] = None,
                  operations: Optional[List[str]] = None, literals: Optional[List[str]] = None,
                  static_members: Optional[List[str]] = None, abstract_operations: Optional[List[str]] = None,
                  diagram: Optional[str] = None, x: Optional[int] = None, y: Optional[int] = None,
                  stereotypes=None, near: Optional[str] = None) -> str:
        kind = kind.lower().strip()
        if kind not in ("class", "abstract class", "abstract", "interface", "enumeration", "enum"):
            raise VppError("kind musi być jednym z: class, abstract class, interface, enumeration")
        if any(r.name == name for r in self.p.classifiers()):
            raise VppError(f"Klasa {name} już istnieje.")
        d = self.p.find_diagram(diagram, "ClassDiagram") if diagram else self._default_class_diagram()
        near_shape = None
        if near and (x is None or y is None):
            near_shape = self.p.shape_of(self.p.find_class(near).id, d.id)
        cid, vid = self.new_id(), self.new_id()
        ent: List[Tuple[str, object]] = []
        srefs = self._stereo_refs(kind, stereotypes)
        if srefs:
            ent.append(("stereotypes", Lst(srefs)))
        if kind in ("abstract", "abstract class"):
            ent.append(("abstract", Raw("T")))
        t = self.ts()
        ent += [("_modelEditable", Raw("T")), ("_masterViewId", Raw(f'"{vid}"')), ("pmAuthor", string(self.author)),
                ("lastModifiedTime", Raw(str(t))), ("pmCreateDateTime", Raw(f'"{t}"')),
                ("_modelViews", Lst([self.model_view(d.id, vid)])), ("pmLastModified", Raw(f'"{t}"'))]
        row = self.add_me(Obj(cid, name, "Class", ent), "Class", None, name)
        self.append_root(cid)
        static_members = set(static_members or [])
        abstract_operations = set(abstract_operations or [])
        kids = []
        for a in attributes or []:
            pa = parse_attribute(a)
            kids.append(self._attribute_obj(pa, pa["name"] in static_members))
        for o in operations or []:
            po = parse_operation(o)
            kids.append(self._operation_obj(po, name, po["name"] in static_members,
                                            po["name"] in abstract_operations))
        for l in literals or []:
            kids.append(Obj(self.new_id(), l, "EnumerationLiteral",
                            self.bookkeeping()[:4] + [("classifiers", Lst([ref(cid)]))] + self.bookkeeping()[4:]))
        if kids:
            row.obj.set("Child", Lst(kids), before="pmLastModified")
        # shape
        w, h = self._size_for(row)
        w = max([w] + [_text_width("«" + n + "»") for n in _as_list(stereotypes)])
        if x is None or y is None:
            x, y = self._free_spot(d.id, w, h, near_shape)
        sh = self._add_class_shape(d, row, x, y, w, h, vid=vid)
        warn = self._overlap_warning(d.id, sh.id)
        k = {"abstract": "abstract class", "enum": "enumeration"}.get(kind, kind)
        return f"Dodano {k} {name} na diagramie {d.name} w ({x}, {y}), rozmiar {w}x{h}, składowych: {len(kids)}" + warn

    # ------------------------------------------------------------ class diagrams
    def add_class_diagram(self, name: str, like: Optional[str] = None, folder: Optional[str] = None) -> str:
        """A new, empty class diagram (a copy of the options of ``like`` or of the main class diagram),
        optionally inside a Model folder (created when missing)."""
        if any(d.name == name for d in self.p.dg.values()):
            raise VppError(f"Diagram {name!r} już istnieje.")
        src = self.p.find_diagram(like, "ClassDiagram") if like else self._default_class_diagram()
        did = self.new_id()
        t = self.ts()
        o = parse(dump(src.obj))
        o.id, o.name, o.name_raw = did, name, None
        o.remove("parentModel")
        for k, v in (("pmCreateDateTime", Raw(f'"{t}"')), ("pmLastModified", Raw(f'"{t}"')),
                     ("creationTime", Raw(str(t))), ("lastModified", Raw(str(t))),
                     ("diagramPreviewData_id", string(self.new_id())), ("zoomRatio", Raw("1.0")),
                     ("Child", Raw("NULL")), ("customizedSortDiagramElementIds", Raw("NULL")),
                     ("hiddenDiagramElementIds", Raw("NULL"))):
            if o.has(k) or k in ("Child", "zoomRatio"):
                o.set(k, v)
        o.set("pmAuthor", string(self.author))
        self.p.dg[did] = Row("DIAGRAM", did, o, "ClassDiagram", None, name)
        self.dirty_dg.add(did)
        self.append_diagram_root(did)
        if folder:
            fo = self.resolve_folder(folder)
            self.place_diagram(did, fo)
            return f"Dodano pusty diagram klas {name!r} w folderze {fo.name!r}."
        return f"Dodano pusty diagram klas {name!r}."

    def add_to_diagram(self, diagram: str, classes: List[str], relationships: bool = True,
                       positions: Optional[Dict[str, List[int]]] = None, columns: Optional[int] = None,
                       route: bool = True) -> str:
        """Draw EXISTING classes on a class diagram (a second view of the same model element) and, when
        ``relationships`` is true, every relationship of the model whose two ends are drawn there.
        With ``route=True`` the connectors created by this call are routed orthogonally; existing
        connectors on the diagram are left untouched."""
        d = self.p.find_diagram(diagram, "ClassDiagram")
        positions = positions or {}
        rows = [self.p.find_class(c) for c in classes]
        gap_x, gap_y, max_w = 70, 100, 1500
        shapes = self._class_shapes(d.id)
        cy = (max(self.p.geometry(s)[1] + self.p.geometry(s)[3] for s in shapes) + gap_y) if shapes else 40
        cx, rowh, col = 40, 0, 0
        added = []
        for cls in rows:
            if self.p.shape_of(cls.id, d.id):
                continue
            w, h = self._size_for(cls)
            if cls.name in positions:
                x, y = positions[cls.name]
            else:
                if col and ((columns and col >= columns) or (not columns and cx + w > max_w)):
                    cx, cy, rowh, col = 40, cy + rowh + gap_y, 0, 0
                x, y = cx, cy
                cx += w + gap_x
                rowh = max(rowh, h)
                col += 1
            sh = self._add_class_shape(d, cls, x, y, w, h)
            self.link_view(cls, d.id, sh.id)
            added.append(cls.name)
        nrel = 0
        if relationships:
            before = {s.id for s, _a, _b in self._connector_rows(d.id)}
            nrel = self._draw_relationships(d)
            if route and nrel:
                created = [s for s, _a, _b in self._connector_rows(d.id) if s.id not in before]
                self._route_connector_rows(d, created)
        return (f"Diagram {d.name}: dodano klasy {', '.join(added) or '(żadnej nowej)'}"
                + (f"; relacje na diagramie: {nrel}" if relationships else ""))

    def _draw_relationships(self, d: Row) -> int:
        """Connectors for model relationships whose both ends are drawn on ``d`` and that have none there yet."""
        drawn = {s.model for s in self._class_shapes(d.id)}
        have = {s.model for s in self.p.shapes_on(d.id) if s.model}
        n = 0
        for r in list(self.p.me.values()):
            if (r.id in have or not r.parent or r.parent not in self.p.me
                    or r.model_type not in ("Generalization", "Realization", "Usage", "Dependency", "Association")):
                continue
            path = f"{self.model_path(r.parent)}:{r.id}"
            o = r.obj
            if r.model_type == "Association":
                a, b = o.get("from"), o.get("to")
                if not (isinstance(a, Obj) and isinstance(b, Obj)):
                    continue
                ia, ib = self.p._end_cls(a), self.p._end_cls(b)
                if ia not in drawn or ib not in drawn or ia == ib:
                    continue
                sa, sb = self.p.shape_of(ia, d.id), self.p.shape_of(ib, d.id)
                vid = self.new_id()
                self.add_de(parse(_assoc_connector(vid, path, d.id, sa.id, sb.id, self._cgeom(sa, sb))),
                            "Association", d.id, r.id)
            else:
                f, t = o.get("fromModel"), o.get("toModel")
                if not (isinstance(f, Raw) and isinstance(t, Raw)):
                    continue
                ia, ib = ref_id(f.text), ref_id(t.text)
                if ia not in drawn or ib not in drawn:
                    continue
                sa, sb = self.p.shape_of(ia, d.id), self.p.shape_of(ib, d.id)
                vid = self.new_id()
                sts = self.p.stereotype_names(o)
                cap = (_cap_w(sts[0]), 15) if sts else (20, 0)
                self.add_de(parse(_simple_connector(vid, r.model_type, path, d.id, sa.id, sb.id,
                                                    self._cgeom(sa, sb), cap)),
                            r.model_type, d.id, r.id)
            self.append_to_diagram(d.id, vid)
            self.link_view(r, d.id, vid)
            n += 1
        return n

    def _route_connector_rows(self, d: Row, rows: List[Row]) -> int:
        """Route only the given connector shapes orthogonally, leaving other connectors on the diagram untouched."""
        from . import layout as L
        shapes = self._class_shapes(d.id)
        index = {s.id: i for i, s in enumerate(shapes)}
        boxes = [tuple(self.p.geometry(s)) for s in shapes]
        conns = []
        for s in rows:
            if s.model_type == "Class" or s.parent is not None:
                continue
            f, t = s.obj.get("_fromShape"), s.obj.get("_toShape")
            if not (isinstance(f, Raw) and isinstance(t, Raw)):
                continue
            a, b = ref_id(f.text), ref_id(t.text)
            if a in index and b in index and a != b:
                conns.append((s, index[a], index[b]))
        if not conns:
            return 0
        routes = L.route_edges(boxes, [(i, j) for _, i, j in conns])
        routed = 0
        for (s, i, j), rt in zip(conns, routes):
            if rt.get("straight"):
                continue
            self._write_route(s, boxes[i], boxes[j], rt)
            routed += 1
        return routed

    # ------------------------------------------------------------ relationships
    def _rel_container(self, kind: str) -> str:
        root = [r for r in self.p.by_type("ModelRelationshipContainer") if r.name == "relationships" and r.parent is None]
        if not root:
            rid = self.new_id()
            self.add_me(Obj(rid, "relationships", "ModelRelationshipContainer", self.bookkeeping()), "ModelRelationshipContainer", None, "relationships")
            self.append_root(rid)
            root_id = rid
        else:
            root_id = root[0].id
        for r in self.p.by_type("ModelRelationshipContainer"):
            if r.name == kind and r.parent == root_id:
                return f"{root_id}:{r.id}"
        cid = self.new_id()
        self.add_me(Obj(cid, kind, "ModelRelationshipContainer", self.bookkeeping()), "ModelRelationshipContainer", root_id, kind)
        rr = self.p.me[root_id]
        _append_ref(rr.obj, "Child", f"{root_id}:{cid}")
        self.touch(rr)
        return f"{root_id}:{cid}"

    def _contain(self, cpath: str, rid: str):
        cid = ref_id(cpath)
        c = self.p.me[cid]
        _append_ref(c.obj, "Child", f"{cpath}:{rid}")
        self.touch(c)

    def _backref(self, cls_id: str, key: str, path: str):
        r = self.p.me[cls_id]
        _append_ref(r.obj, key, path)
        self.touch(r)

    def add_relationship(self, kind: str, source: str, target: str,
                         source_multiplicity: Optional[str] = None, source_role: Optional[str] = None,
                         target_multiplicity: Optional[str] = None, target_role: Optional[str] = None,
                         stereotype: Optional[str] = None, diagram: Optional[str] = None) -> str:
        """kind: generalization (source=subclass, target=superclass), realization (source=class, target=interface),
        dependency (source uses target), association, directed (arrow at target), aggregation / composition
        (source = whole, diamond at source). The model relationship is always created; the diagram connector is
        skipped when either endpoint is not drawn on ``diagram``."""
        kind = kind.lower().strip()
        a, b = self.p.find_class(source), self.p.find_class(target)
        if diagram:
            d = self.p.find_diagram(diagram, "ClassDiagram")
        else:
            try:
                d = self._default_class_diagram()
            except VppError:
                d = None
        sa = self.p.shape_of(a.id, d.id) if d else None
        sb = self.p.shape_of(b.id, d.id) if d else None
        draw = bool(sa and sb)
        note = ""
        if not draw:
            if d is None:
                note = " (bez linii: brak diagramu klas)"
            else:
                missing = [c.name for c, sh in ((a, sa), (b, sb)) if sh is None]
                if len(missing) == 1:
                    note = f" (bez linii na diagramie {d.name}: klasa {missing[0]} nie jest na nim narysowana)"
                else:
                    note = f" (bez linii na diagramie {d.name}: klasy {', '.join(missing)} nie są na nim narysowane)"
        rid = self.new_id()
        if kind in ("generalization", "realization", "dependency", "usage"):
            mtype = {"generalization": "Generalization", "realization": "Realization"}.get(kind, "Usage")
            # VP stores general/interface/supplier... as: Generalization from=general to=specific,
            # Realization from=interface to=class, Usage from=client to=supplier.
            frm, to = (b, a) if mtype in ("Generalization", "Realization") else (a, b)
            ent: List[Tuple[str, object]] = []
            if stereotype:
                ent.append(("stereotypes", Lst([ref(self._stereotype(stereotype, mtype))])))
            vid = self.new_id() if draw else None
            t = self.ts()
            ent += [("_modelEditable", Raw("T")), ("toModel", ref(to.id))]
            if draw:
                ent.append(("_masterViewId", Raw(f'"{vid}"')))
            ent += [("pmAuthor", string(self.author)), ("lastModifiedTime", Raw(str(t))), ("pmCreateDateTime", Raw(f'"{t}"'))]
            if draw:
                ent.append(("_modelViews", Lst([self.model_view(d.id, vid)])))
            ent += [("fromModel", ref(frm.id)), ("pmLastModified", Raw(f'"{t}"'))]
            cpath = self._rel_container(mtype)
            self.add_me(Obj(rid, None, mtype, ent, "NULL"), mtype, ref_id(cpath), None)
            self._contain(cpath, rid)
            path = f"{cpath}:{rid}"
            self._backref(frm.id, "FromSimpleRelationships", path)
            self._backref(to.id, "ToSimpleRelationships", path)
            if draw:
                fs, ts_ = self.p.shape_of(frm.id, d.id), self.p.shape_of(to.id, d.id)
                self.add_de(parse(_simple_connector(vid, mtype, path, d.id, fs.id, ts_.id, self._cgeom(fs, ts_),
                                                    (_cap_w(stereotype), 15) if stereotype else (20, 0))), mtype, d.id, rid)
                self.append_to_diagram(d.id, vid)
            txt = {"Generalization": f"{a.name} --|> {b.name}", "Realization": f"{a.name} ..|> {b.name}"}.get(
                mtype, f"{a.name} ..> {b.name}" + (f" «{stereotype}»" if stereotype else ""))
            return "Dodano relację " + txt + note
        if kind not in ("association", "directed", "directed association", "aggregation", "composition"):
            raise VppError("kind: generalization, realization, dependency, association, directed, aggregation, composition")
        agg = {"composition": "67", "aggregation": "66"}.get(kind)
        nav_from = "2" if kind.startswith("directed") else None
        e1 = self._end("from", a.id, source_multiplicity, source_role, agg, nav_from)
        e2 = self._end("to", b.id, target_multiplicity, target_role, None, None)
        vid = self.new_id() if draw else None
        t = self.ts()
        ent = [("_modelEditable", Raw("T"))]
        if draw:
            ent.append(("_masterViewId", Raw(f'"{vid}"')))
        ent += [("pmAuthor", string(self.author)), ("lastModifiedTime", Raw(str(t))), ("pmCreateDateTime", Raw(f'"{t}"'))]
        if draw:
            ent.append(("_modelViews", Lst([self.model_view(d.id, vid)])))
        ent += [("from", e1), ("to", e2), ("pmLastModified", Raw(f'"{t}"'))]
        cpath = self._rel_container("Association")
        self.add_me(Obj(rid, None, "Association", ent, "NULL"), "Association", ref_id(cpath), None)
        self._contain(cpath, rid)
        path = f"{cpath}:{rid}"
        self._backref(a.id, "FromEndRelationships", f"{path}${e1.id}")
        self._backref(b.id, "ToEndRelationships", f"{path}${e2.id}")
        if draw:
            self.add_de(parse(_assoc_connector(vid, path, d.id, sa.id, sb.id, self._cgeom(sa, sb))), "Association", d.id, rid)
            self.append_to_diagram(d.id, vid)
        sym = {"composition": "*--", "aggregation": "o--"}.get(kind, "-->" if nav_from else "--")
        la = " ".join(v for v in (source_multiplicity, source_role) if v)
        lb = " ".join(v for v in (target_multiplicity, target_role) if v)
        return (f"Dodano {kind}: {a.name}" + (f' "{la}"' if la else "") + f" {sym}"
                + (f' "{lb}"' if lb else "") + f" {b.name}" + note)

    def _end(self, side, cls_id, mult, role, aggregation, navigable) -> Obj:
        t = self.ts()
        ent: List[Tuple[str, object]] = [("visibility", Raw("65")), ("_modelEditable", Raw("T")), ("pmAuthor", string(self.author)),
                                         ("lastModifiedTime", Raw(str(t))), ("pmCreateDateTime", Raw(f'"{t}"')), ("_modelViews", Raw("NULL"))]
        if navigable is not None:
            ent.append(("navigable", Raw(navigable)))
        ent.append(("qualifier", Obj(self.new_id(), "", "Qualifier",
                                     [("pmAuthor", string(self.author)), ("pmCreateDateTime", Raw(f'"{t}"')), ("_modelViews", Raw("NULL")),
                                      ("lastModifiedTime", Raw(str(t))), ("_modelEditable", Raw("T"))], '""')))
        if aggregation:
            ent.append(("aggregationKind", Raw(aggregation)))
        ent += [("type", ref(cls_id)), ("EndModelElement", ref(cls_id))]
        if mult:
            ent.append(("multiplicity", string(mult)))
        ent.append(("Direction", Raw("0" if side == "from" else "1")))
        return Obj(self.new_id(), role, "AssociationEnd", ent, None if role else "NULL")

    def remove_relationship(self, rel_id: str) -> str:
        r = self.p.me.get(rel_id)
        if not r or r.model_type not in ("Association", "Generalization", "Realization", "Usage", "Dependency"):
            raise VppError(f"Nie ma relacji o id {rel_id}. Id znajdziesz w list_relationships.")
        # container + back-refs + connectors
        for c in self.p.me.values():
            changed = False
            for key in ("Child", "FromSimpleRelationships", "ToSimpleRelationships", "FromEndRelationships", "ToEndRelationships"):
                v = c.obj.get(key)
                if isinstance(v, Lst):
                    keep = [it for it in v.items if not (isinstance(it, Raw) and it.text.startswith("<") and
                                                         ref_id(it.text) == rel_id)]
                    if len(keep) != len(v.items):
                        changed = True
                        if keep:
                            v.items = keep
                        else:
                            c.obj.remove(key)
            if changed:
                self.touch(c)
        for sh in [x for x in self.p.de.values() if x.model == rel_id]:
            d = self.p.dg[sh.diagram]
            v = d.obj.get("Child")
            if isinstance(v, Lst):
                v.items = [it for it in v.items if not (isinstance(it, Raw) and it.text == f"<{sh.diagram}:{sh.id}>")]
            self.dirty_dg.add(d.id)
            self.p.conn.execute("delete from DIAGRAM_ELEMENT where ID=?", (sh.id,))
            del self.p.de[sh.id]
            self.dirty_de.discard(sh.id)
        self.p.conn.execute("delete from MODEL_ELEMENT where ID=?", (rel_id,))
        del self.p.me[rel_id]
        self.dirty_me.discard(rel_id)
        return f"Usunięto relację {rel_id}"

    # ------------------------------------------------------------ connector geometry
    def _cgeom(self, fs: Row, ts_: Row) -> dict:
        return _connector_geometry(self.p.geometry(fs), self.p.geometry(ts_))

    def _reset_connector(self, r: Row):
        """Put one connector back to a straight border-to-border line, clearing orthogonal routing state."""
        f, t = r.obj.get("_fromShape"), r.obj.get("_toShape")
        if not (isinstance(f, Raw) and isinstance(t, Raw)):
            return
        fid, tid = ref_id(f.text), ref_id(t.text)
        if fid not in self.p.de or tid not in self.p.de:
            return
        gf, gt = self.p.geometry(self.p.de[fid]), self.p.geometry(self.p.de[tid])
        g = _connector_geometry(gf, gt)
        o = r.obj
        o.set("_points", Raw(f'"{g["points"]}"'))
        for k, v in (("x", g["x"]), ("y", g["y"]), ("width", g["w"]), ("height", g["h"])):
            o.set(k, Raw(str(v)))
        o.remove("connectorStyle")
        if r.model_type == "Association":
            _clear_end_labels(o)
            r_model = self.p.me.get(r.model) if r.model else None
            a, b = (r_model.obj.get("from"), r_model.obj.get("to")) if r_model is not None else (None, None)
            if isinstance(a, Obj) and isinstance(b, Obj):
                ea, eb = self.p._end(a), self.p._end(b)
                deco = {"A": ea["aggregation"] in ("66", "67") or eb["navigable"] == "2",
                        "B": eb["aggregation"] in ("66", "67") or ea["navigable"] == "2"}
                first, last = _points_ends(g["points"])
                for tag, end, pt, nrm in (("A", ea, first, _outward_normal(gf, first)),
                                          ("B", eb, last, _outward_normal(gt, last))):
                    self._place_labels(o, tag, end, pt, nrm, deco[tag])
        _set_caption(o, g["mid"], _first_point(g["points"]))
        self.dirty_de.add(r.id)

    def _reroute(self, diagram: str, shape_id: str):
        for r in self.p.shapes_on(diagram):
            f, t = r.obj.get("_fromShape"), r.obj.get("_toShape")
            if not (isinstance(f, Raw) and isinstance(t, Raw)):
                continue
            fid, tid = ref_id(f.text), ref_id(t.text)
            if shape_id not in (fid, tid) or fid not in self.p.de or tid not in self.p.de:
                continue
            self._reset_connector(r)


# ------------------------------------------------------------------ helpers
def _append_ref(o: Obj, key: str, target: str):
    v = o.get(key)
    if isinstance(v, Lst):
        v.items.append(ref(target))
    else:
        o.set(key, Lst([ref(target)]))


def _text_width(t: Optional[str]) -> int:
    return int(len(t or "") * 6.1 + 24)


_END_LABEL_KEYS = (
    "hasMultiplicityAShape", "hasMultiplicityBShape", "hasRoleAShape", "hasRoleBShape",
    "multiplicityARectangle", "multiplicityBRectangle", "roleARectangle", "roleBRectangle",
)


def _clear_end_labels(o: Obj):
    for k in _END_LABEL_KEYS:
        if o.has(k):
            o.remove(k)


def _border_point(g, tx, ty):
    x, y, w, h = g
    cx, cy = x + w / 2.0, y + h / 2.0
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return int(w / 2), int(h / 2)
    sx = (w / 2.0) / abs(dx) if dx else float("inf")
    sy = (h / 2.0) / abs(dy) if dy else float("inf")
    k = min(sx, sy)
    return int(round(cx + dx * k - x)), int(round(cy + dy * k - y))


def _connector_geometry(gf, gt) -> dict:
    cf = (gf[0] + gf[2] / 2.0, gf[1] + gf[3] / 2.0)
    ct = (gt[0] + gt[2] / 2.0, gt[1] + gt[3] / 2.0)
    p1 = _border_point(gf, *ct)
    p2 = _border_point(gt, *cf)
    p2f = (p2[0] + gt[0] - gf[0], p2[1] + gt[1] - gf[1])
    minx, maxx = min(p1[0], p2f[0]), max(p1[0], p2f[0])
    miny, maxy = min(p1[1], p2f[1]), max(p1[1], p2f[1])
    mid = ((p1[0] + p2f[0]) // 2, (p1[1] + p2f[1]) // 2)
    return dict(points="%d,%d;%d,%d;" % (p1 + p2), x=minx - 50, y=miny - 50, w=maxx - minx + 100,
                h=maxy - miny + 100, mid=mid)


_COLOR = "(\n\t\t0, \n\t\t0, \n\t\t0, \n\t\t255\n\t)"
_BG = "(\n\t\t122, \n\t\t207, \n\t\t245, \n\t\t255\n\t)"
_FONT = "(\n\t\t@name=\"Dialog\";, \n\t\t@color=(\n\t\t\t0, \n\t\t\t0, \n\t\t\t0, \n\t\t\t255\n\t\t);, \n\t\t@size=11;, \n\t\t@style=0;\n\t)"
_LINE = "(\n\t\t@cap=0;, \n\t\t@transparency=0;, \n\t\t@weight=1.0;, \n\t\t@color=(\n\t\t\t0, \n\t\t\t0, \n\t\t\t0, \n\t\t\t255\n\t\t);, \n\t\t@hasStroke=T;\n\t)"


def _cap_w(name: str) -> int:
    """Width VP gives to a «stereotype» caption (too narrow a box shows ``<<c...``)."""
    return int(4.7 * (len(name) + 4) + 31)


def _caption(mid, w, h, p0=(0, 0)):
    """Caption box. x, y are the top-left corner relative to the FIRST point of the line (checked against a file edited in VP);
    ``mid`` is where the centre of the box should be, in the same coordinates as ``p0`` (relative to the from-shape)."""
    return ("(\n\t\t@x=%d;, \n\t\t@y=%d;, \n\t\t@width=%d;, \n\t\t@height=%d;, \n\t\t@side=1;, \n\t\t@visible=T;, "
            "\n\t\t@internalWidth=-2147483648;, \n\t\t@internalHeight=-2147483648;\n\t)"
            % (mid[0] - w // 2 - p0[0], mid[1] - h // 2 - p0[1], w, h))


def _first_point(points: str):
    a, b = points.split(";")[0].split(",")
    return int(a), int(b)


def _points_ends(points: str):
    pts = [tuple(int(v) for v in q.split(",")) for q in points.split(";") if q.strip()]
    return pts[0], pts[-1]


def _outward_normal(g, pt) -> Tuple[int, int]:
    """Outward unit normal of the border side of shape box ``g`` that point ``pt`` (relative to ``g``) lies on."""
    _, _, w, h = g
    px, py = pt
    dl, dr, dt, db = abs(px), abs(w - px), abs(py), abs(h - py)
    m = min(dl, dr, dt, db)
    sides = []
    if dl == m:
        sides.append((-1, 0))
    if dr == m:
        sides.append((1, 0))
    if dt == m:
        sides.append((0, -1))
    if db == m:
        sides.append((0, 1))
    if len(sides) == 1:
        return sides[0]
    cx, cy = w / 2.0, h / 2.0
    if abs(px - cx) / max(w / 2.0, 1) >= abs(py - cy) / max(h / 2.0, 1):
        return (-1, 0) if px < cx else (1, 0)
    return (0, -1) if py < cy else (0, 1)


def _set_caption(o: Obj, centre, p0, w=None, h=None):
    cap = o.get("_captionUIModel")
    if not isinstance(cap, Lst):
        return
    cur = {it.key: it for it in cap.items if isinstance(it, At)}
    if w is not None:
        cur["width"].value = Raw(str(int(w)))
    if h is not None:
        cur["height"].value = Raw(str(int(h)))
    cw, ch = int(cur["width"].value.text), int(cur["height"].value.text)
    cur["x"].value = Raw(str(int(centre[0] - cw // 2 - p0[0])))
    cur["y"].value = Raw(str(int(centre[1] - ch // 2 - p0[1])))


def _simple_connector(vid, shape_type, meta_path, diagram, fs, tsh, g, cap):
    return ("%s:NULL:%s {\n\tbackground=%s;\n\twidth=%d;\n\ttoPinType=1;\n\tuseToShapeCenter=T;\n\t_captionUIModel=%s;\n\t_toShape=<%s:%s>;\n\t_elementFont=%s;\n\t_points=\"%s\";\n\tmetaModelElement=<%s>;\n\tfromPinType=1;\n\tforeground=%s;\n\ty=%d;\n\t_fromShape=<%s:%s>;\n\tx=%d;\n\tcreatorDiagramType=\"ClassDiagram\";\n\t_lineModel=%s;\n\theight=%d;\n\tuseFromShapeCenter=T;\n}"
            % (vid, shape_type, _BG, g["w"], _caption(g["mid"], *cap, _first_point(g["points"])), diagram, tsh, _FONT, g["points"], meta_path, _COLOR, g["y"], diagram, fs, g["x"], _LINE, g["h"]))


def _assoc_connector(vid, meta_path, diagram, fs, tsh, g):
    return ("%s:NULL:Association {\n\tforeground=%s;\n\tfromPinType=1;\n\t_points=\"%s\";\n\tshowUniqueMultiplicityConstraint=T;\n\tshowStereotypes=T;\n\ttoPinType=1;\n\tshowToRoleName=T;\n\tuseToShapeCenter=T;\n\tshowFromRoleVisibility=T;\n\tcreatorDiagramType=\"ClassDiagram\";\n\t_fromShape=<%s:%s>;\n\tshowOrderedMultiplicityConstraint=T;\n\tuseFromShapeCenter=T;\n\ty=%d;\n\tx=%d;\n\tmetaModelElement=<%s>;\n\tshowToRoleVisibility=T;\n\tshowToMultiplicity=T;\n\tshowFromRoleName=T;\n\t0SwDr=F;\n\theight=%d;\n\twidth=%d;\n\tbackground=%s;\n\t_elementFont=%s;\n\t_captionUIModel=%s;\n\t_toShape=<%s:%s>;\n\t_lineModel=%s;\n\tshowFromMultiplicity=T;\n\tshowMultiplicityConstraints=F;\n}"
            % (vid, _COLOR, g["points"], diagram, fs, g["y"], g["x"], meta_path, g["h"], g["w"], _BG, _FONT, _caption(g["mid"], 20, 0, _first_point(g["points"])), diagram, tsh, _LINE))


# copied from a VP 2026 class shape (TypRabatu), used only when a diagram has no class shape to clone
_CLASS_SHAPE_TEMPLATE = """XXXXXXXXXXXXXXXX:"X":Class {
\tshowOperationType=1;
\tforeground=(
\t\t0,
\t\t0,
\t\t0,
\t\t255
\t);
\tshowAttributeType=1;
\tdisplayAsRobustnessAnalysisIcon=T;
\tshowReceptionType=1;
\tshowEnumerationLiteralType=1;
\tshowParameterNameInOperationSignature=T;
\tconnectToPoint=T;
\ty=40;
\tx=40;
\tmetaModelElement=<XXXXXXXXXXXXXXXX>;
\tlShCmMl=F;
\toverrideAppearanceWithStereotypeIcon=T;
\tmSwTpPts=T;
\tparentConnectorHeaderLength=40;
\tparentConnectorLineLength=10;
\theight=74;
\twpMbs=F;
\t_fillColor=(
\t\t@gradientStyle=1;,
\t\t@transparency=0;,
\t\t@type=1;,
\t\t@color1=(
\t\t\t122,
\t\t\t207,
\t\t\t245,
\t\t\t255
\t\t);
\t);
\twidth=97;
\tshowOperationSignature=T;
\tkSwCsMbSt=T;
\tvisibilityStyle=1;
\tshowInitialAttributeValue=T;
\tbackground=(
\t\t122,
\t\t207,
\t\t245,
\t\t255
\t);
\t_elementFont=(
\t\t@name="Dialog";,
\t\t@color=(
\t\t\t0,
\t\t\t0,
\t\t\t0,
\t\t\t255
\t\t);,
\t\t@size=11;,
\t\t@style=0;
\t);
\t_captionUIModel=(
\t\t@x=0;,
\t\t@y=0;,
\t\t@width=97;,
\t\t@height=30;,
\t\t@side=12;,
\t\t@visible=T;,
\t\t@internalWidth=-2147483648;,
\t\t@internalHeight=-2147483648;
\t);
\tinterfaceBall=F;
\t_lineModel=(
\t\t@cap=0;,
\t\t@transparency=0;,
\t\t@weight=1.0;,
\t\t@color=(
\t\t\t0,
\t\t\t0,
\t\t\t0,
\t\t\t255
\t\t);,
\t\t@hasStroke=T;
\t);
}""".replace(",\n", ", \n")
