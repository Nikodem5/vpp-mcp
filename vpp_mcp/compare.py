"""Read-only comparison of the class models of two .vpp files."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

from .project import Project, Row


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


def _member_texts(p: Project, row: Row, rename: Optional[Dict[str, str]] = None,
                  owner_rename: Optional[Tuple[str, str]] = None) -> Dict[str, list]:
    """Member lines exactly as vpp_list_classes(with_members=true) writes them, optionally with
    class names in references mapped through ``rename``."""
    orig_name_of = p.name_of
    if rename:
        def mapped(ref_text: str) -> str:
            name = orig_name_of(ref_text)
            return rename.get(name, name)
        p.name_of = mapped
    try:
        m = p.member_lines(row)
    finally:
        p.name_of = orig_name_of
    attrs = [a["text"] + (" {static}" if a["static"] else "") for a in m["attributes"]]
    ops = []
    for o in m["operations"]:
        text = o["text"]
        if owner_rename and o.get("constructor"):
            old, new = owner_rename
            if text[1:].startswith(old + "("):
                text = text[0] + new + text[1 + len(old):]
        ops.append(text + (" {static}" if o["static"] else "") + (" {abstract}" if o["abstract"] else ""))
    return {"attributes": attrs, "operations": ops, "literals": list(m["literals"])}


def _relation_text(rel: dict, rename: Optional[Dict[str, str]]) -> str:
    """Relationship text with only its endpoint class names mapped through ``rename``."""
    if not rename:
        return rel["text"]
    m = lambda n: rename.get(n, n)
    kind = rel["kind"]
    if kind == "generalization":
        return f"{m(rel['subclass'])} --|> {m(rel['superclass'])}"
    if kind == "realization":
        return f"{m(rel['class'])} ..|> {m(rel['interface'])}"
    if kind == "dependency":
        st = rel.get("stereotype")
        return f"{m(rel['from'])} ..> {m(rel['to'])}" + (f" «{st}»" if st else "")
    if kind in ("association", "directed association", "aggregation", "composition"):
        a, b = rel["from"], rel["to"]
        sym = {"composition": "*--", "aggregation": "o--", "directed association": "-->"}.get(kind, "--")
        la = (a["multiplicity"] or "") + ((" " + a["role"]) if a["role"] else "")
        lb = (b["multiplicity"] or "") + ((" " + b["role"]) if b["role"] else "")
        return f'{m(a["class"])} "{la}" {sym} "{lb}" {m(b["class"])}'
    return rel["text"]


def _relationships(p: Project, rename: Optional[Dict[str, str]]) -> List[Tuple[str, str, str]]:
    """(kind, canonical text, original text) for every class relationship, excluding use-case ones."""
    out = []
    for rel in p.relationships():
        if rel["kind"] == "association (use case)":
            continue
        raw = rel["text"]
        out.append((rel["kind"], _relation_text(rel, rename) if rename else raw, raw))
    return out


def _diff_names(raw_before: List[str], canon_before: List[str],
                raw_after: List[str]) -> Tuple[List[str], List[str]]:
    """Multiset difference of member texts; added entries keep after-file names,
    removed entries keep before-file names."""
    b_pairs = sorted(zip(canon_before, raw_before))
    a_pairs = sorted((x, x) for x in raw_after)
    b_count = Counter(c for c, _ in b_pairs)
    a_count = Counter(c for c, _ in a_pairs)
    added = []
    for canon, count in a_count.items():
        excess = count - b_count.get(canon, 0)
        if excess > 0:
            raws = sorted(raw for c, raw in a_pairs if c == canon)
            added.extend(raws[:excess])
    removed = []
    for canon, count in b_count.items():
        excess = count - a_count.get(canon, 0)
        if excess > 0:
            raws = sorted(raw for c, raw in b_pairs if c == canon)
            removed.extend(raws[:excess])
    return sorted(added), sorted(removed)


def _diff_relationships(before: List[Tuple[str, str, str]],
                        after: List[Tuple[str, str, str]]) -> Tuple[List[dict], List[dict]]:
    b_count = Counter((k, c) for k, c, _ in before)
    a_count = Counter((k, c) for k, c, _ in after)
    added = []
    for key, count in a_count.items():
        excess = count - b_count.get(key, 0)
        if excess > 0:
            raws = sorted(raw for k, c, raw in after if (k, c) == key)
            added.extend({"kind": key[0], "text": raw} for raw in raws[:excess])
    removed = []
    for key, count in b_count.items():
        excess = count - a_count.get(key, 0)
        if excess > 0:
            raws = sorted(raw for k, c, raw in before if (k, c) == key)
            removed.extend({"kind": key[0], "text": raw} for raw in raws[:excess])
    added.sort(key=lambda r: (r["kind"], r["text"]))
    removed.sort(key=lambda r: (r["kind"], r["text"]))
    return added, removed


def _compare(before: Project, after: Project) -> dict:
    before_rows = sorted(before.classifiers(), key=lambda r: r.id)
    after_rows = sorted(after.classifiers(), key=lambda r: r.id)
    before_by_id = {r.id: r for r in before_rows}
    after_by_id = {r.id: r for r in after_rows}

    pairs: List[Tuple[Row, Row]] = []
    renamed = []
    rename_map: Dict[str, str] = {}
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
            rename_map[old_name] = new_name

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

    before_raw = {}
    before_canon = {}
    for r in before_rows:
        owner = None
        if rename_map:
            new_name = rename_map.get(r.name or "")
            if new_name is not None and new_name != (r.name or ""):
                owner = (r.name or "", new_name)
        before_raw[r.id] = _member_texts(before, r)
        before_canon[r.id] = _member_texts(before, r, rename_map, owner) if rename_map else before_raw[r.id]
    after_raw = {r.id: _member_texts(after, r) for r in after_rows}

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
        b_raw, b_can, a_raw = before_raw[rb.id], before_canon[rb.id], after_raw[ra.id]
        for field in ("attributes", "operations", "literals"):
            added, removed = _diff_names(b_raw[field], b_can[field], a_raw[field])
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

    before_rels = _relationships(before, rename_map)
    after_rels = _relationships(after, None)
    rel_added, rel_removed = _diff_relationships(before_rels, after_rels)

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
