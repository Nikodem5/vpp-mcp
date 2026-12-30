"""Read-only comparison of the sequence diagrams of two .vpp files.

Each diagram is turned into indented text lines in top-to-bottom order (messages, combined fragments with their operands,
refs); two versions of a diagram are compared as such line lists. Elements renamed under the same ID (classes, referenced
diagrams) are read under their new names on the "before" side, so a rename alone is not a difference.
"""
from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from .compare import ProjectView, diff_grouped, renamed_class_info
from .notation import Obj, Raw
from .project import Project, Row, VppError, ref_id, ref_in_frame
from .sequence import OPERATOR_NAME, message_kind, op_signature, root_frame_id

Pair = Tuple[Row, Row]
Owners = Optional[Dict[str, Tuple[str, str]]]


def compare_sequence_files(path_before: str, path_after: str, diagram: Optional[str] = None) -> dict:
    """Compare the sequence diagrams (all of them, or the one named ``diagram``) and return the diff as a dict."""
    before = Project(path_before)
    try:
        after = Project(path_after)
        try:
            return _compare(before, after, diagram)
        finally:
            after.close()
    finally:
        before.close()


class _Index:
    """Lookups over one project, built once; element names are read through a view passed by the caller."""

    def __init__(self, p: Project):
        self.diagrams = sorted((d for d in p.dg.values() if d.model_type == "InteractionDiagram"), key=lambda d: d.id)
        self.children: Dict[str, List[Row]] = defaultdict(list)
        self.messages: List[Tuple[Row, str, str]] = []      # (message, from element ref, to element ref)
        for _, r in sorted(p.me.items()):
            self.children[r.parent].append(r)
            if r.model_type == "Message":
                f, t = r.obj.get("from"), r.obj.get("to")
                if isinstance(f, Obj) and isinstance(t, Obj):
                    self.messages.append((r, f.text("EndModelElement") or "", t.text("EndModelElement") or ""))
        self.shapes: Dict[Tuple[str, str], Row] = {}        # (diagram ID, model element ID) -> shape
        for _, s in sorted(p.de.items()):
            self.shapes.setdefault((s.diagram, s.model), s)
        self.frame_names: Dict[str, str] = {}               # root frame ID -> diagram name
        for d in self.diagrams:
            frame = _frame_or_none(d)
            if frame:
                self.frame_names[frame] = d.name or ""


def _frame_or_none(d: Row) -> Optional[str]:
    try:
        return root_frame_id(d)
    except VppError:
        return None


# ------------------------------------------------------------------ names
def _class_name(view: Project, row: Row) -> str:
    bc = row.obj.get("baseClassifier")
    if isinstance(bc, Raw):
        return view.name_of(bc.text)
    return row.obj.text("baseClassifier_string") or ""


def _endpoint(view: Project, end_text: str) -> str:
    """How a message end or a lifeline covered by a ref is written."""
    e = view.me.get(ref_id(end_text))
    if e is None:
        return "?"
    name = e.name or ""
    if e.model_type == "InteractionActor":
        return name
    if e.model_type == "Gate":
        return name or "Gate"
    if e.model_type == "InteractionLifeLine":
        cls = _class_name(view, e)
        if cls:
            return f"{name}:{cls}"
        return name or ":?"
    return "?"


def _participants(view: Project, index: _Index, frame: str) -> List[Tuple[str, str]]:
    """(element ID, text) of every actor and lifeline of a frame; gates are not participants."""
    out = []
    for r in index.children.get(frame, []):
        if r.model_type == "InteractionActor":
            out.append((r.id, f"actor {r.name or ''}"))
        elif r.model_type == "InteractionLifeLine":
            name, cls = r.name or "", _class_name(view, r)
            if cls:
                text = f"{name} : {cls}" if name else f":{cls}"
            else:
                text = name or ":?"
            out.append((r.id, text))
    return out


# ------------------------------------------------------------------ vertical position
def _abs_y(p: Project, shape: Row) -> float:
    """Absolute y of a shape: VP stores a child shape (``_parent``) relative to its parent."""
    y = 0.0
    seen = set()
    cur: Optional[Row] = shape
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        y += float(cur.obj.text("y", "0") or 0)
        cur = p.de.get(cur.parent) if cur.parent else None
    return y


def _message_y(p: Project, shape: Optional[Row], diagram_id: str) -> Optional[float]:
    """Height of a message arrow: its first point is relative to the sending shape."""
    if shape is None:
        return None
    from_shape = shape.obj.get("_fromShape")
    if isinstance(from_shape, Raw):
        origin = p.de.get(ref_id(from_shape.text))
        if origin is not None and origin.diagram == diagram_id:
            first = shape.obj.text("_points", "").split(";")[0].split(",")
            try:
                return _abs_y(p, origin) + float(first[1])
            except (IndexError, ValueError):
                pass
    return _abs_y(p, shape)


# ------------------------------------------------------------------ flow lines
class _Flow:
    """The lines of one diagram, as read through ``view``."""

    def __init__(self, view: Project, index: _Index, diagram: Row, renamed_owners: Owners = None,
                 renamed_frames: Optional[Dict[str, str]] = None):
        self.view = view
        self.index = index
        self.diagram = diagram
        self.renamed_owners = renamed_owners
        self.renamed_frames = renamed_frames or {}
        self.frame = root_frame_id(diagram)
        self.messages = {m.id: (m, f, t) for m, f, t in index.messages
                         if ref_in_frame(f, self.frame) or ref_in_frame(t, self.frame)}
        self.nested = set()     # IDs of messages that sit in some operand of this frame
        pending = [self.frame]
        seen = set()
        while pending:
            cid = pending.pop()
            if cid in seen:
                continue
            seen.add(cid)
            for r in index.children.get(cid, []):
                pending.append(r.id)
                if r.model_type == "InteractionOperand":
                    self.nested.update(ref_id(x) for x in r.obj.refs("messages"))

    def lines(self) -> List[str]:
        top = [mid for mid in self.messages if mid not in self.nested]
        return self._container(self.frame, top, 0)

    def _container(self, cid: str, message_ids: List[str], depth: int) -> List[str]:
        """Direct children of a frame or operand, top to bottom."""
        row = self.view.me.get(cid)
        child_order = _positions(row.obj.refs("Child") if row else [])
        message_order = _positions(row.obj.refs("messages") if row else [])
        items = []
        for r in self.index.children.get(cid, []):
            if r.model_type in ("CombinedFragment", "InteractionOccurrence"):
                shape = self.index.shapes.get((self.diagram.id, r.id))
                y = _abs_y(self.view, shape) if shape else None
                items.append((_sort_key(y, [], child_order, r.id), r))
        for mid in message_ids:
            if mid in self.messages:
                m = self.messages[mid][0]
                y = _message_y(self.view, self.index.shapes.get((self.diagram.id, mid)), self.diagram.id)
                number = [int(x) for x in (m.obj.text("sequenceNumber") or "").split(".") if x.isdigit()]
                items.append((_sort_key(y, number, message_order, mid), m))
        out: List[str] = []
        for _, r in sorted(items, key=lambda item: item[0]):
            if r.model_type == "Message":
                out.append("  " * depth + self._message(*self.messages[r.id]))
            elif r.model_type == "CombinedFragment":
                out.extend(self._fragment(r, depth))
            else:
                out.append("  " * depth + self._ref(r))
        return out

    def _message(self, m: Row, from_ref: str, to_ref: str) -> str:
        sender = self.view.me.get(ref_id(from_ref))
        kind = "found" if sender is not None and sender.model_type == "Gate" else message_kind(m.obj)
        action = m.obj.get("actionType")
        operation = action.get("operation") if isinstance(action, Obj) else None
        signature = op_signature(self.view, operation, self.renamed_owners) if isinstance(operation, Raw) else None
        name = m.name or ""
        if kind == "create":
            label = signature or (name if name and name != "create" else "create")
        elif kind == "return":
            label = name
        else:
            label = signature or name
        line = f"[{kind}] {_endpoint(self.view, from_ref)} -> {_endpoint(self.view, to_ref)}"
        return f"{line}: {label}" if label else line

    def _fragment(self, cf: Row, depth: int) -> List[str]:
        indent = "  " * depth
        code = cf.obj.text("interactionOperator")
        try:
            op = OPERATOR_NAME.get(int(code), f"op{code}")
        except (TypeError, ValueError):
            op = "alt" if code is None else str(code)
        operands = [self.view.me.get(ref_id(x)) for x in cf.obj.refs("Child")]
        operands = [r for r in operands if r is not None and r.model_type == "InteractionOperand"]
        if not operands:
            operands = [r for r in self.index.children.get(cf.id, []) if r.model_type == "InteractionOperand"]
        if not operands:
            return [indent + op]
        out: List[str] = []
        for i, operand in enumerate(operands):
            g = operand.obj.get("guard")
            guard = (g.text("constraint") or "").strip() if isinstance(g, Obj) else ""
            if i and op == "alt":
                head = "else" if guard in ("", "else") else f"else [{guard}]"
            else:
                head = f"{op} [{guard}]" if guard else op
            out.append(indent + head)
            out.extend(self._container(operand.id, [ref_id(x) for x in operand.obj.refs("messages")], depth + 1))
        return out

    def _ref(self, r: Row) -> str:
        frame = ref_id(r.obj.text("refersTo") or "")
        if frame in self.renamed_frames:
            target = self.renamed_frames[frame]
        else:
            target = self.index.frame_names.get(frame) or r.name or "?"
        covers = sorted(_endpoint(self.view, x) for x in r.obj.refs("coveredLifeLines"))
        return f"ref {target} [{', '.join(covers)}]" if covers else f"ref {target}"


def _positions(refs: List[str]) -> Dict[str, int]:
    return {ref_id(x): i for i, x in enumerate(refs)}


def _sort_key(y: Optional[float], number: List[int], order: Dict[str, int], elem_id: str) -> tuple:
    return (0 if y is not None else 1, y if y is not None else 0, number, order.get(elem_id, 10 ** 9), elem_id)


def _flow_diff(before_raw: List[str], before_canon: List[str], after: List[str]) -> List[str]:
    """Unchanged lines and additions as in ``after``, removals as in ``before``; [] when nothing differs."""
    if before_canon == after:
        return []
    out: List[str] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, before_canon, after, autojunk=False).get_opcodes():
        if tag == "equal":
            out.extend(f"  {line}" for line in after[j1:j2])
        else:
            out.extend(f"- {line}" for line in before_raw[i1:i2])
            out.extend(f"+ {line}" for line in after[j1:j2])
    return out


# ------------------------------------------------------------------ comparison
def _match(before: List[Row], after: List[Row]) -> Tuple[List[Pair], List[Row], List[Row]]:
    """(pairs, only before, only after): by diagram ID first, then by exact name in ID order."""
    before_by_id = {d.id: d for d in before}
    after_by_id = {d.id: d for d in after}
    shared = set(before_by_id) & set(after_by_id)
    pairs = [(before_by_id[i], after_by_id[i]) for i in sorted(shared)]

    by_name: Dict[str, List[Row]] = defaultdict(list)
    for d in after:
        if d.id not in shared:
            by_name[d.name or ""].append(d)
    removed = []
    for d in before:
        if d.id in shared:
            continue
        candidates = by_name.get(d.name or "")
        if candidates:
            pairs.append((d, candidates.pop(0)))
        else:
            removed.append(d)
    added = [d for group in by_name.values() for d in group]
    return pairs, removed, added


def _compare(before: Project, after: Project, diagram: Optional[str]) -> dict:
    renamed_ids, renamed_owners = renamed_class_info(before, after)
    canon = ProjectView(before, renamed_ids)
    before_index, after_index = _Index(before), _Index(after)
    pairs, only_before, only_after = _match(before_index.diagrams, after_index.diagrams)

    renamed_frames: Dict[str, str] = {}
    renamed = []
    for db, da in pairs:
        old, new = db.name or "", da.name or ""
        if old != new:
            renamed.append({"from": old, "to": new})
            frame = _frame_or_none(db)
            if frame:
                renamed_frames[frame] = new

    added = sorted(d.name or "" for d in only_after)
    removed = sorted(d.name or "" for d in only_before)

    if diagram is not None:
        names = {d.name or "" for d in before_index.diagrams + after_index.diagrams}
        if diagram not in names:
            raise VppError(f"Nie ma diagramu sekwencji {diagram!r} w żadnym z plików. "
                           f"Dostępne: {', '.join(sorted(names))}")
        pairs = [(db, da) for db, da in pairs if diagram in (db.name or "", da.name or "")]
        added = [n for n in added if n == diagram]
        removed = [n for n in removed if n == diagram]
        renamed = [r for r in renamed if diagram in (r["from"], r["to"])]

    changed = []
    for db, da in pairs:
        entry: Dict[str, object] = {"name": da.name or ""}

        frame_b, frame_a = root_frame_id(db), root_frame_id(da)
        before_parts = [
            (canon_text, raw_text, eid)
            for (eid, raw_text), (_, canon_text) in zip(_participants(before, before_index, frame_b),
                                                        _participants(canon, before_index, frame_b))
        ]
        after_parts = [(text, text, eid) for eid, text in _participants(after, after_index, frame_a)]
        parts_added, parts_removed = diff_grouped(before_parts, after_parts)
        if parts_added or parts_removed:
            entry["participants"] = {"added": sorted(parts_added), "removed": sorted(parts_removed)}

        flow = _flow_diff(
            _Flow(before, before_index, db).lines(),
            _Flow(canon, before_index, db, renamed_owners, renamed_frames).lines(),
            _Flow(after, after_index, da).lines(),
        )
        if flow:
            entry["flow"] = flow

        if len(entry) > 1:
            changed.append(entry)

    renamed.sort(key=lambda r: (r["from"], r["to"]))
    changed.sort(key=lambda c: (c["name"], repr(c)))
    return {
        "identical": not (added or removed or renamed or changed),
        "diagrams": {"added": added, "removed": removed, "renamed": renamed, "changed": changed},
    }
