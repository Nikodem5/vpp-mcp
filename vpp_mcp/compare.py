"""Read-only comparison of the class models of two .vpp files."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

from .project import Project, Row, ref_id


class ProjectView(Project):
    """A loaded project seen with renamed element IDs resolved to their new names."""

    def __init__(self, project: Project, renamed_ids: Dict[str, str]):
        self.__dict__.update(project.__dict__)
        self._renamed_ids = renamed_ids

    def name_of(self, ref_text: str) -> str:
        rid = ref_id(ref_text)
        if rid in self._renamed_ids:
            return self._renamed_ids[rid]
        return super().name_of(ref_text)


_ProjectView = ProjectView


def renamed_class_info(before: Project, after: Project) -> Tuple[Dict[str, str], Dict[str, Tuple[str, str]]]:
    """Class IDs renamed under the same element ID, as (id -> new name, id -> (old name, new name))."""
    before_by_id = {r.id: r for r in before.classifiers()}
    after_by_id = {r.id: r for r in after.classifiers()}
    renamed_ids: Dict[str, str] = {}
    renamed_owners: Dict[str, Tuple[str, str]] = {}
    for rid in sorted(set(before_by_id) & set(after_by_id)):
        old_name = before_by_id[rid].name or ""
        new_name = after_by_id[rid].name or ""
        if old_name != new_name:
            renamed_ids[rid] = new_name
            renamed_owners[rid] = (old_name, new_name)
    return renamed_ids, renamed_owners


def compare_files(path_before: str, path_after: str) -> dict:
    """Compare class models and relationships of two projects and return the diff as a dict."""
    before = Project(path_before)
    try:
        after = Project(path_after)
        try:
            return _compare(before, after)
        finally:
            after.close()
    finally:
        before.close()


def _member_entries(p: Project, row: Row,
                    renamed_ids: Optional[Dict[str, str]] = None,
                    owner_rename: Optional[Tuple[str, str]] = None) -> Dict[str, List[Tuple[str, str]]]:
    """Member lines as vpp_list_classes(with_members=true) writes them, paired with member element IDs."""
    view = _ProjectView(p, renamed_ids) if renamed_ids else p
    m = view.member_lines(row)
    children = row.obj.children()
    attr_ids = [c.id for c in children if c.type == "Attribute"]
    op_ids = [c.id for c in children if c.type == "Operation"]
    lit_ids = [c.id for c in children if c.type == "EnumerationLiteral"]
    attrs = [(cid, a["text"] + (" {static}" if a["static"] else ""))
             for cid, a in zip(attr_ids, m["attributes"])]
    ops = []
    for cid, o in zip(op_ids, m["operations"]):
        text = o["text"]
        if owner_rename and o.get("constructor"):
            old, new = owner_rename
            if text[1:].startswith(old + "("):
                text = text[0] + new + text[1 + len(old):]
        text += (" {static}" if o["static"] else "") + (" {abstract}" if o["abstract"] else "")
        ops.append((cid, text))
    lits = [(cid, lit) for cid, lit in zip(lit_ids, m["literals"])]
    return {"attributes": attrs, "operations": ops, "literals": lits}


def format_member_lines(project: Project, row: Row) -> Dict[str, list]:
    """Attributes, operations and literals in the notation exposed by vpp_list_classes."""
    entries = _member_entries(project, row)
    return {field: [text for _, text in items] for field, items in entries.items()}


def _relationship_items(p: Project, renamed_ids: Optional[Dict[str, str]] = None
                        ) -> List[Tuple[Tuple[str, str], dict, str]]:
    """(group key, raw payload, relationship ID) for every class relationship, excluding use-case ones."""
    raw = [r for r in p.relationships() if r["kind"] != "association (use case)"]
    if not renamed_ids:
        return [((r["kind"], r["text"]), {"kind": r["kind"], "text": r["text"]}, r["id"]) for r in raw]
    view = _ProjectView(p, renamed_ids)
    canon = {r["id"]: r for r in view.relationships() if r["kind"] != "association (use case)"}
    out = []
    for r in raw:
        c = canon[r["id"]]
        out.append(((r["kind"], c["text"]), {"kind": r["kind"], "text": r["text"]}, r["id"]))
    return out


def diff_grouped(before: List[Tuple[object, object, str]],
                 after: List[Tuple[object, object, str]]) -> Tuple[List[object], List[object]]:
    """Multiset difference by (canonical) group key.

    Added entries come from ``after``; removed entries come from ``before``. When several
    before entries share a canonical key but have different raw texts, element IDs choose
    which persisted entries are unchanged, so the removed raw text comes from the deleted one.
    """
    before_groups: Dict[object, List[Tuple[object, str]]] = defaultdict(list)
    after_groups: Dict[object, List[Tuple[object, str]]] = defaultdict(list)
    for key, payload, eid in before:
        before_groups[key].append((payload, eid))
    for key, payload, eid in after:
        after_groups[key].append((payload, eid))

    added: List[object] = []
    removed: List[object] = []
    for key in sorted(set(before_groups) | set(after_groups), key=repr):
        bs = before_groups.get(key, [])
        as_ = after_groups.get(key, [])
        if len(as_) > len(bs):
            excess = len(as_) - len(bs)
            candidates = sorted(as_, key=lambda x: (repr(x[0]), x[1]))
            added.extend(payload for payload, _ in candidates[:excess])
        elif len(bs) > len(as_):
            after_ids = Counter(eid for _, eid in as_)
            matched = set()
            for i, (_, eid) in enumerate(bs):
                if after_ids[eid] > 0:
                    after_ids[eid] -= 1
                    matched.add(i)
            need = max(0, len(as_) - len(matched))
            if need:
                candidates = [i for i in range(len(bs)) if i not in matched]
                candidates.sort(key=lambda i: (repr(bs[i][0]), bs[i][1]))
                matched.update(candidates[:need])
            removed.extend(payload for i, (payload, _) in enumerate(bs) if i not in matched)
    return added, removed


_diff_grouped = diff_grouped


def _compare(before: Project, after: Project) -> dict:
    before_rows = sorted(before.classifiers(), key=lambda r: r.id)
    after_rows = sorted(after.classifiers(), key=lambda r: r.id)
    before_by_id = {r.id: r for r in before_rows}
    after_by_id = {r.id: r for r in after_rows}

    pairs: List[Tuple[Row, Row]] = []
    renamed = []
    renamed_ids: Dict[str, str] = {}
    used_before = set()
    used_after = set()

    # 1. element ID
    for rid in sorted(set(before_by_id) & set(after_by_id)):
        rb, ra = before_by_id[rid], after_by_id[rid]
        pairs.append((rb, ra))
        used_before.add(rid)
        used_after.add(rid)
        old_name, new_name = rb.name or "", ra.name or ""
        if old_name != new_name:
            renamed.append({"from": old_name, "to": new_name})
            renamed_ids[rid] = new_name

    # 2. exact name among the leftovers (delete + recreate with the same name)
    by_name_before: Dict[str, List[Row]] = defaultdict(list)
    by_name_after: Dict[str, List[Row]] = defaultdict(list)
    for r in before_rows:
        if r.id not in used_before:
            by_name_before[r.name or ""].append(r)
    for r in after_rows:
        if r.id not in used_after:
            by_name_after[r.name or ""].append(r)
    for name in sorted(set(by_name_before) & set(by_name_after)):
        for rb, ra in zip(by_name_before[name], by_name_after[name]):
            pairs.append((rb, ra))
            used_before.add(rb.id)
            used_after.add(ra.id)

    changed = []
    for rb, ra in pairs:
        entry: Dict[str, object] = {"name": ra.name or ""}
        kind_b, kind_a = before.kind_of(rb), after.kind_of(ra)
        if kind_b != kind_a:
            entry["kind"] = {"from": kind_b, "to": kind_a}
        st_b = set(before.user_stereotypes(rb))
        st_a = set(after.user_stereotypes(ra))
        if st_b != st_a:
            entry["stereotypes"] = {"added": sorted(st_a - st_b), "removed": sorted(st_b - st_a)}

        owner = None
        new_name = renamed_ids.get(rb.id)
        if new_name is not None and new_name != (rb.name or ""):
            owner = (rb.name or "", new_name)
        b_raw = _member_entries(before, rb)
        b_can = _member_entries(before, rb, renamed_ids, owner) if renamed_ids else b_raw
        a_raw = _member_entries(after, ra)
        for field in ("attributes", "operations", "literals"):
            before_items = [
                (canon_text, raw_text, mid)
                for (mid, raw_text), (_, canon_text) in zip(b_raw[field], b_can[field])
            ]
            after_items = [(text, text, mid) for mid, text in a_raw[field]]
            added, removed = _diff_grouped(before_items, after_items)
            added.sort()
            removed.sort()
            if added or removed:
                entry[field] = {"added": added, "removed": removed}
        if len(entry) > 1:
            changed.append(entry)

    added_classes = sorted(
        ({"name": r.name or "", "kind": after.kind_of(r)} for r in after_rows if r.id not in used_after),
        key=lambda x: (x["name"], x["kind"]),
    )
    removed_classes = sorted(
        ({"name": r.name or "", "kind": before.kind_of(r)} for r in before_rows if r.id not in used_before),
        key=lambda x: (x["name"], x["kind"]),
    )
    renamed.sort(key=lambda x: (x["from"], x["to"]))
    changed.sort(key=lambda x: (x["name"], repr(x)))

    before_rels = _relationship_items(before, renamed_ids)
    after_rels = _relationship_items(after)
    rel_added, rel_removed = _diff_grouped(before_rels, after_rels)
    rel_added.sort(key=lambda r: (r["kind"], r["text"]))
    rel_removed.sort(key=lambda r: (r["kind"], r["text"]))

    identical = not (added_classes or removed_classes or renamed or changed or rel_added or rel_removed)
    return {
        "identical": identical,
        "classes": {
            "added": added_classes,
            "removed": removed_classes,
            "renamed": renamed,
            "changed": changed,
        },
        "relationships": {
            "added": rel_added,
            "removed": rel_removed,
        },
    }
