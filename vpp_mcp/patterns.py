"""Design patterns (creational and structural) as ready-made changes of the class model (tool ``vpp_apply_pattern``).

Every pattern is a function that calls the same :class:`~vpp_mcp.edit.Editor` operations a person would use
by hand (new classes, members, relationships, stereotypes). Nothing here writes to the file directly, so the
result is verified like any other edit. Role names (Budowniczy, Kierownik, ...) become class stereotypes,
which is what a design-patterns study usually has to show.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from .edit import Editor, parse_operation
from .project import VppError

LABELS = {
    "pl": {
        "singleton": "Singleton",
        "builder": "Budowniczy", "concrete_builder": "Konkretny budowniczy", "director": "Kierownik",
        "product": "Produkt",
        "creator": "Wytwórca", "concrete_creator": "Wytwórca konkretny", "concrete_product": "Produkt konkretny",
        "abstract_factory": "Fabryka abstrakcyjna", "concrete_factory": "Fabryka konkretna",
        "abstract_product": "Produkt abstrakcyjny",
        "prototype": "Prototyp", "concrete_prototype": "Prototyp konkretny",
        "target": "Cel", "adapter": "Adapter", "adaptee": "Adaptowany", "client": "Klient",
        "facade": "Fasada", "subsystem": "Podsystem",
        "component": "Komponent", "concrete_component": "Konkretny komponent",
        "decorator": "Dekorator", "concrete_decorator": "Konkretny dekorator",
        "leaf": "Liść", "composite": "Kompozyt",
    },
    "en": {
        "singleton": "Singleton",
        "builder": "Builder", "concrete_builder": "ConcreteBuilder", "director": "Director", "product": "Product",
        "creator": "Creator", "concrete_creator": "ConcreteCreator", "concrete_product": "ConcreteProduct",
        "abstract_factory": "AbstractFactory", "concrete_factory": "ConcreteFactory",
        "abstract_product": "AbstractProduct",
        "prototype": "Prototype", "concrete_prototype": "ConcretePrototype",
        "target": "Target", "adapter": "Adapter", "adaptee": "Adaptee", "client": "Client",
        "facade": "Facade", "subsystem": "Subsystem",
        "component": "Component", "concrete_component": "ConcreteComponent",
        "decorator": "Decorator", "concrete_decorator": "ConcreteDecorator",
        "leaf": "Leaf", "composite": "Composite",
    },
}

COMMON = {"diagram", "positions", "stereotypes", "language", "fragment_diagram", "fragment_context", "fragment_folder"}


def _lower_first(s: str) -> str:
    return s[:1].lower() + s[1:]


def _req(a: Dict[str, Any], key: str, pattern: str):
    if a.get(key) in (None, "", []):
        raise VppError(f"Wzorzec {pattern}: brakuje parametru {key!r}.")
    return a[key]


def _str_req(a: Dict[str, Any], key: str, pattern: str) -> str:
    v = _req(a, key, pattern)
    if not isinstance(v, str) or not v.strip():
        raise VppError(f"Wzorzec {pattern}: parametr {key!r} musi być niepustą nazwą klasy.")
    return v.strip()


def _str_opt(a: Dict[str, Any], key: str, pattern: str, default: Optional[str] = None) -> Optional[str]:
    v = a.get(key)
    if v is None:
        v = default
    if v is None:
        return None
    if not isinstance(v, str) or not v.strip():
        raise VppError(f"Wzorzec {pattern}: parametr {key!r} musi być niepustą nazwą klasy.")
    return v.strip()


def _names(value: Any, key: str, pattern: str, required: bool = True) -> List[str]:
    if value in (None, ""):
        if required:
            raise VppError(f"Wzorzec {pattern}: brakuje parametru {key!r}.")
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise VppError(f"Wzorzec {pattern}: parametr {key!r} musi być nazwą klasy albo listą nazw klas.")
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise VppError(f"Wzorzec {pattern}: parametr {key!r} może zawierać tylko niepuste nazwy klas.")
        name = item.strip()
        if name not in out:
            out.append(name)
    if required and not out:
        raise VppError(f"Wzorzec {pattern}: brakuje parametru {key!r}.")
    return out


def _op_texts(value: Any, key: str, pattern: str, required: bool = False) -> Optional[List[str]]:
    if value is None:
        if required:
            raise VppError(f"Wzorzec {pattern}: brakuje parametru {key!r}.")
        return None
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise VppError(f"Wzorzec {pattern}: parametr {key!r} musi być listą metod w notacji UML.")
    out = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise VppError(f"Wzorzec {pattern}: parametr {key!r} może zawierać tylko niepuste teksty metod.")
        parse_operation(item)
        out.append(item.strip())
    if required and not out:
        raise VppError(f"Wzorzec {pattern}: brakuje parametru {key!r}.")
    return out


def _dedupe_ops(ops: List[str]) -> List[str]:
    by_name: Dict[str, str] = {}
    for text in ops:
        by_name[parse_operation(text)["name"]] = text
    return list(by_name.values())


class _Ctx:
    """State of one pattern application."""

    def __init__(self, ed: Editor, a: Dict[str, Any]):
        self.ed, self.a = ed, a
        self.diagram: Optional[str] = a.get("diagram")
        self.positions: Dict[str, List[int]] = a.get("positions") or {}
        self.lang = a.get("language", "pl")
        if self.lang not in LABELS:
            raise VppError("language: pl albo en")
        self.use_stereotypes = bool(a.get("stereotypes", True))
        self.log: List[str] = []
        self.parts: List[str] = []          # classes taking part in the pattern, in order
        self.roles: List[str] = []          # "Role: Class"

    # ------------------------------------------------------------ helpers
    def label(self, role: str) -> str:
        return LABELS[self.lang][role]

    def exists(self, name: str) -> bool:
        return any(r.name == name for r in self.ed.p.classifiers())

    def role(self, cls: str, role: str):
        self.roles.append(f"{self.label(role)}: {cls}")
        if cls not in self.parts:
            self.parts.append(cls)

    def new_class(self, name: str, kind: str, attributes=None, operations=None, role: Optional[str] = None,
                  near: Optional[str] = None, static_members=None, abstract_operations=None):
        x, y = self.positions.get(name, (None, None))
        st = [self.label(role)] if (role and self.use_stereotypes) else None
        self.log.append(self.ed.add_class(name, kind, attributes, operations, None, static_members,
                                          abstract_operations, self.diagram, x, y, st, near))
        if role:
            self.role(name, role)
        elif name not in self.parts:
            self.parts.append(name)

    def mark(self, cls: str, role: str):
        """Role stereotype on an EXISTING class (keeps stereotypes from other patterns)."""
        self.role(cls, role)
        if self.use_stereotypes:
            self.log.append(self.ed.add_stereotype(cls, self.label(role)))

    def add_ops(self, cls: str, operations: Optional[List[str]]):
        """Add operations that are not present on the class yet (matched by operation name)."""
        if not operations:
            return
        row = self.ed.p.find_class(cls)
        have = {m.name for m in row.obj.children() if m.type == "Operation"}
        for text in _dedupe_ops(list(operations)):
            name = parse_operation(text)["name"]
            if name in have:
                continue
            self.log.append(self.ed.add_operation(cls, text))
            have.add(name)

    def ops(self, cls: str) -> Dict[str, str]:
        """Non-constructor operations of an existing class as {name: UML text}."""
        row = self.ed.p.find_class(cls)
        out: Dict[str, str] = {}
        for o in self.ed.p.member_lines(row)["operations"]:
            if o["constructor"]:
                continue
            po = parse_operation(o["text"])
            out[po["name"]] = o["text"]
        return out

    def inherit(self, child: str, parent: str):
        """realization when the parent is an interface, generalization otherwise."""
        kind = self.ed.p.kind_of(self.ed.p.find_class(parent))
        self.rel("realization" if kind == "interface" else "generalization", child, parent)

    def has_rel(self, kind: str, src: str, tgt: str, stereotype: Optional[str]) -> bool:
        for x in self.ed.p.relationships():
            k = x["kind"]
            if kind == "generalization" and k == "generalization" and (x["subclass"], x["superclass"]) == (src, tgt):
                return True
            if kind == "realization" and k == "realization" and (x["class"], x["interface"]) == (src, tgt):
                return True
            if kind == "dependency" and k == "dependency" and (x["from"], x["to"]) == (src, tgt) \
                    and (x.get("stereotype") or None) == (stereotype or None):
                return True
        return False

    def rel(self, kind: str, src: str, tgt: str, stereotype: Optional[str] = None, **kw):
        if kind in ("generalization", "realization", "dependency") and self.has_rel(kind, src, tgt, stereotype):
            return
        self.log.append(self.ed.add_relationship(kind, src, tgt, stereotype=stereotype, diagram=self.diagram, **kw))

    def fit(self, *names: str):
        for n in names:
            try:
                self.ed.fit_class(n, self.diagram)
            except VppError:
                pass            # not drawn on this diagram


# ---------------------------------------------------------------------------- Singleton
def p_singleton(c: _Ctx):
    a, ed = c.a, c.ed
    cls = _req(a, "class", "singleton")
    row = ed.p.find_class(cls)
    if ed.p.kind_of(row) != "class":
        raise VppError(f"Singleton: {cls} jest {ed.p.kind_of(row)}; wzorzec dotyczy zwykłej klasy.")
    inst, acc = a.get("instance_field", "instance"), a.get("accessor", "getInstance")
    names = {m.name for m in row.obj.children()}
    for n in (inst, acc):
        if n in names:
            raise VppError(f"Singleton: {cls} ma już składową {n!r}. Zmień instance_field / accessor.")
    c.log.append(ed.add_attribute(cls, f"-{inst} : {cls}", static=True))
    ctors = [o for o in ed.p.member_lines(row)["operations"] if o["constructor"]]
    if len(ctors) > 1:
        raise VppError(f"Singleton: {cls} ma {len(ctors)} konstruktory; zostaw jeden albo zmień ręcznie.")
    if ctors:
        c.log.append(ed.change_operation(cls, cls, "-" + ctors[0]["text"][1:]))
    else:
        c.log.append(ed.add_operation(cls, f"-{cls}()"))
    c.log.append(ed.add_operation(cls, f"+{acc}() : {cls}", static=True))
    c.role(cls, "singleton")
    if c.use_stereotypes:
        c.log.append(ed.add_stereotype(cls, c.label("singleton")))
    callers = []
    for x in ed.p.relationships():
        if x["kind"] == "dependency" and x["to"] == cls:
            callers.append(x["from"])
        elif x["kind"] in ("association", "directed association", "aggregation", "composition"):
            if x["to"]["class"] == cls:
                callers.append(x["from"]["class"])
    if a.get("drop_parameters"):
        for other in ed.p.classifiers():
            if other.name == cls:
                continue
            for op in ed.p.member_lines(other)["operations"]:
                po = parse_operation(op["text"])
                keep = [(n, t) for n, t in po["params"] if t != cls]
                if len(keep) != len(po["params"]):
                    text = f"{po['vis']}{po['name']}({', '.join(f'{n} : {t}' for n, t in keep)})" \
                           + (f" : {po['ret']}" if po["ret"] else "")
                    c.log.append(ed.change_operation(other.name, po["name"], text))
                    c.fit(other.name)
                    if other.name not in callers:
                        callers.append(other.name)
    for u in sorted(set(callers)):
        if u not in c.parts:
            c.parts.append(u)
    c.fit(cls)
    if callers:
        c.log.append(f"Klienci singletona (powinni brać instancję przez {cls}.{acc}()): {', '.join(sorted(set(callers)))}")


# ---------------------------------------------------------------------------- Builder
def p_builder(c: _Ctx):
    a, ed = c.a, c.ed
    product = _req(a, "product", "builder")
    ed.p.find_class(product)
    steps: List[str] = _req(a, "steps", "builder")
    b = a.get("builder", f"{product}Builder")
    cb = a.get("concrete_builder", f"Concrete{b}")
    dr = a.get("director", f"{product}Director")
    res = a.get("result_operation", f"+pobierz{product}() : {product}")
    # the director's operation takes every distinct parameter of the steps
    params: List[Tuple[str, str]] = []
    for s in steps:
        for n, t in parse_operation(s)["params"]:
            if n not in [p[0] for p in params]:
                params.append((n, t))
    dop = a.get("director_operation") or ("+konstruuj(" + ", ".join(f"{n} : {t}" for n, t in params) + ") : void")
    ctor = a.get("concrete_constructor") or []
    attrs = a.get("concrete_attributes") or [f"-{_lower_first(product)} : {product}"]
    for n in (b, cb, dr):
        if c.exists(n):
            raise VppError(f"Budowniczy: klasa {n} już istnieje. Podaj inne nazwy (builder, concrete_builder, director).")
    # changes of the product: the constructor shrinks to what is mandatory, the rest is added step by step
    pc = a.get("product_constructor")
    if pc:
        if any(o["constructor"] for o in ed.p.member_lines(ed.p.find_class(product))["operations"]):
            c.log.append(ed.change_operation(product, product, pc))
        else:
            c.log.append(ed.add_operation(product, pc))
    for t in a.get("product_operations") or []:
        c.log.append(ed.add_operation(product, t))
    if a.get("mark_product", True):
        c.mark(product, "product")
    else:
        c.parts.append(product)
    c.new_class(b, "interface", None, list(steps) + [res], "builder", near=product)
    c.new_class(cb, "class", attrs,
                ([f"+{cb}({', '.join(ctor)})"] if ctor else []) + list(steps) + [res], "concrete_builder", near=b)
    c.new_class(dr, "class", None, [f"+{dr}({_lower_first(b)} : {b})", dop], "director", near=b)
    c.rel("realization", cb, b)
    c.rel("dependency", cb, product, "create")
    c.rel("directed", dr, b, source_multiplicity="0..*", target_multiplicity="1", target_role=_lower_first(b))
    for cl in a.get("clients") or []:
        ed.p.find_class(cl)
        c.rel("dependency", cl, dr, "create")
        c.rel("dependency", cl, cb, "create")
        if cl not in c.parts:
            c.parts.append(cl)
    c.fit(product)


# ---------------------------------------------------------------------------- Factory method
def p_factory_method(c: _Ctx):
    a, ed = c.a, c.ed
    product = _req(a, "product", "factory_method")
    prow = ed.p.find_class(product)
    concrete = _req(a, "concrete_products", "factory_method")
    if isinstance(concrete, str):
        concrete = [concrete]
    creator = a.get("creator", f"{product}Creator")
    fm = a.get("factory_method", f"utworz{product}")
    cc = a.get("concrete_creators") or [f"{p}Creator" for p in concrete]
    if len(cc) != len(concrete):
        raise VppError("factory_method: concrete_creators musi mieć tyle elementów co concrete_products.")
    fparams = a.get("factory_params") or ""
    pk = ed.p.kind_of(prow)
    c.role(product, "product")
    if c.use_stereotypes and not ed.p.user_stereotypes(prow):
        c.log.append(ed.add_stereotype(product, c.label("product")))
    ops = [f"+{fm}({fparams}) : {product}"] + list(a.get("creator_operations") or [])
    c.new_class(creator, "abstract class", None, ops, "creator", near=product, abstract_operations=[fm])
    for cp, cr in zip(concrete, cc):
        ed.p.find_class(cp)
        c.mark(cp, "concrete_product")
        c.new_class(cr, "class", None, [f"+{fm}({fparams}) : {product}"], "concrete_creator", near=creator)
        c.rel("generalization", cr, creator)
        c.rel("dependency", cr, cp, "create")
        if not c.has_rel("realization" if pk == "interface" else "generalization", cp, product, None):
            c.rel("realization" if pk == "interface" else "generalization", cp, product)
    c.rel("dependency", creator, product, "use")
    c.fit(product)


# ---------------------------------------------------------------------------- Abstract factory
def p_abstract_factory(c: _Ctx):
    a, ed = c.a, c.ed
    factory = _str_req(a, "factory", "abstract_factory")
    products = _req(a, "products", "abstract_factory")        # [{"name": AbstractProduct, "method": "utworzX"}]
    families = _req(a, "families", "abstract_factory")        # [{"name": "FabrykaX", "products": {AbstractProduct: ConcreteProduct}}]
    if not isinstance(products, list):
        raise VppError("Fabryka abstrakcyjna: products musi być listą obiektów {\"name\": ..., \"method\": ...}.")
    if not isinstance(families, list):
        raise VppError("Fabryka abstrakcyjna: families musi być listą obiektów {\"name\": ..., \"products\": {...}}.")
    norm_products: List[Tuple[str, str]] = []
    seen_products = set()
    for i, p in enumerate(products):
        if not isinstance(p, dict):
            raise VppError(f"Fabryka abstrakcyjna: products[{i}] musi być obiektem.")
        name = p.get("name")
        if not isinstance(name, str) or not name.strip():
            raise VppError(f"Fabryka abstrakcyjna: products[{i}] wymaga niepustego pola 'name'.")
        name = name.strip()
        method = p.get("method")
        if method is not None and (not isinstance(method, str) or not method.strip()):
            raise VppError(f"Fabryka abstrakcyjna: products[{i}].method musi być niepustą nazwą metody.")
        if name in seen_products:
            raise VppError(f"Fabryka abstrakcyjna: produkt {name!r} występuje dwa razy na liście products.")
        seen_products.add(name)
        norm_products.append((name, method.strip() if method else f"utworz{name}"))
    norm_families: List[Tuple[str, Dict[str, str]]] = []
    seen_families = set()
    for i, fam in enumerate(families):
        if not isinstance(fam, dict):
            raise VppError(f"Fabryka abstrakcyjna: families[{i}] musi być obiektem.")
        fn = fam.get("name")
        if not isinstance(fn, str) or not fn.strip():
            raise VppError(f"Fabryka abstrakcyjna: families[{i}] wymaga niepustego pola 'name'.")
        fn = fn.strip()
        if fn in seen_families:
            raise VppError(f"Fabryka abstrakcyjna: rodzina {fn!r} występuje dwa razy.")
        seen_families.add(fn)
        prods = fam.get("products")
        if prods is None:
            prods = {}
        if not isinstance(prods, dict):
            raise VppError(f"Fabryka abstrakcyjna: families[{i}].products musi być mapą {{produkt abstrakcyjny: produkt konkretny}}.")
        norm_prods: Dict[str, str] = {}
        for ap, cp in prods.items():
            if not isinstance(ap, str) or not ap.strip() or not isinstance(cp, str) or not cp.strip():
                raise VppError(f"Fabryka abstrakcyjna: rodzina {fn}: mapowanie produktów musi mieć niepuste nazwy klas.")
            norm_prods[ap.strip()] = cp.strip()
        norm_families.append((fn, norm_prods))
    clients = _names(a.get("clients"), "clients", "abstract_factory", required=False)
    if c.exists(factory):
        raise VppError(f"Fabryka abstrakcyjna: klasa {factory} już istnieje.")
    methods: Dict[str, str] = {}
    ops = []
    for pname, method in norm_products:
        ed.p.find_class(pname)
        methods[pname] = method
        ops.append(f"+{methods[pname]}() : {pname}")
        c.role(pname, "abstract_product")
        if c.use_stereotypes and not ed.p.user_stereotypes(ed.p.find_class(pname)):
            c.log.append(ed.add_stereotype(pname, c.label("abstract_product")))
    first = norm_products[0][0]
    c.new_class(factory, "interface", None, ops, "abstract_factory", near=first)
    for fn, prods in norm_families:
        if c.exists(fn):
            raise VppError(f"Fabryka abstrakcyjna: klasa {fn} już istnieje.")
        c.new_class(fn, "class", None, ops, "concrete_factory", near=factory)
        c.rel("realization", fn, factory)
        for ap, cp in prods.items():
            if ap not in methods:
                raise VppError(f"Rodzina {fn}: {ap!r} nie jest na liście products.")
            if not c.exists(cp):
                kind = ed.p.kind_of(ed.p.find_class(ap))
                c.new_class(cp, "class", None, None, "concrete_product", near=ap)
                c.rel("realization" if kind == "interface" else "generalization", cp, ap)
            else:
                c.mark(cp, "concrete_product")
            c.rel("dependency", fn, cp, "create")
    for cl in clients:
        ed.p.find_class(cl)
        c.rel("dependency", cl, factory, "use")
        if cl not in c.parts:
            c.parts.append(cl)


# ---------------------------------------------------------------------------- Prototype
def p_prototype(c: _Ctx):
    a, ed = c.a, c.ed
    cls = _req(a, "class", "prototype")
    row = ed.p.find_class(cls)
    iface = a.get("prototype", "Prototyp")
    method = a.get("clone_method", "klonuj")
    if any(m.name == method for m in row.obj.children()):
        raise VppError(f"Prototyp: {cls} ma już składową {method!r}.")
    if not c.exists(iface):
        c.new_class(iface, "interface", None, [f"+{method}() : {iface}"], "prototype", near=cls)
    else:
        c.role(iface, "prototype")
    c.log.append(ed.add_operation(cls, f"+{method}() : {cls}"))
    c.mark(cls, "concrete_prototype")
    c.rel("realization", cls, iface)
    for cl in a.get("clients") or []:
        ed.p.find_class(cl)
        c.rel("dependency", cl, iface, "use")
        if cl not in c.parts:
            c.parts.append(cl)
    c.fit(cls)


# ---------------------------------------------------------------------------- Adapter
def _adapter_ops(c: _Ctx, target: str, spec: Any) -> List[str]:
    target_ops = c.ops(target)
    if spec is None:
        return list(target_ops.values())
    out: List[str] = []
    if isinstance(spec, dict):
        for src, val in spec.items():
            if not isinstance(src, str) or not src.strip():
                raise VppError("Adapter: klucze mapy operations muszą być nazwami metod klasy target.")
            src = src.strip()
            if val is None or val == "":
                if src not in target_ops:
                    raise VppError(f"Adapter: klasa {target} nie ma metody {src!r}.")
                out.append(target_ops[src])
            elif not isinstance(val, str) or not val.strip():
                raise VppError(f"Adapter: mapowanie metody {src!r} musi być tekstem metody albo pustą wartością.")
            elif "(" in val:
                out.append(val.strip())
            else:
                if src not in target_ops:
                    raise VppError(f"Adapter: klasa {target} nie ma metody {src!r}.")
                po = parse_operation(target_ops[src])
                params = ", ".join(f"{n} : {t}" for n, t in po["params"])
                out.append(f"{po['vis']}{val.strip()}({params})" + (f" : {po['ret']}" if po["ret"] else ""))
        return _dedupe_ops(out)
    if isinstance(spec, list):
        for item in spec:
            if not isinstance(item, str) or not item.strip():
                raise VppError("Adapter: operations może zawierać tylko nazwy metod albo teksty metod w notacji UML.")
            item = item.strip()
            if "(" in item:
                out.append(item)
            else:
                if item not in target_ops:
                    raise VppError(f"Adapter: klasa {target} nie ma metody {item!r}; podaj pełny tekst metody UML.")
                out.append(target_ops[item])
        return _dedupe_ops(out)
    raise VppError("Adapter: operations musi być listą nazw/tekstów metod albo mapą {metoda targetu: nowa metoda/tekst}.")


def p_adapter(c: _Ctx):
    a, ed = c.a, c.ed
    target = _str_req(a, "target", "adapter")
    adaptee = _str_req(a, "adaptee", "adapter")
    if target == adaptee:
        raise VppError("Adapter: target i adaptee muszą być różnymi klasami.")
    adapter = _str_opt(a, "adapter", "adapter", f"{target}Adapter")
    if adapter in (target, adaptee):
        raise VppError(f"Adapter: nazwa adapter musi być różna od target ({target}) i adaptee ({adaptee}).")
    if c.exists(adapter):
        raise VppError(f"Adapter: klasa {adapter} już istnieje. Podaj inną nazwę (adapter).")
    mode_raw = a.get("mode", "object")
    if not isinstance(mode_raw, str):
        raise VppError("Adapter: mode musi być 'object' albo 'class'.")
    mode = mode_raw.strip().lower().replace(" ", "_")
    if mode in ("object", "object_adapter"):
        mode = "object"
    elif mode in ("class", "class_adapter"):
        mode = "class"
    else:
        raise VppError("Adapter: mode musi być 'object' (domyślnie) albo 'class'.")
    target_kind = _str_opt(a, "target_kind", "adapter", "interface").lower().replace("_", " ")
    if target_kind not in ("interface", "abstract class", "abstract", "class"):
        raise VppError("Adapter: target_kind musi być 'interface', 'abstract class' albo 'class'.")
    target_ops_param = _op_texts(a.get("target_operations"), "target_operations", "adapter")
    adaptee_ops_param = _op_texts(a.get("adaptee_operations"), "adaptee_operations", "adapter")
    clients = _names(a.get("client"), "client", "adapter", required=False)
    for cl in clients:
        if cl in (target, adapter, adaptee):
            raise VppError(f"Adapter: klient {cl!r} nie może być klasą wzorca (target/adapter/adaptee).")
    if not c.exists(target):
        kind = "abstract class" if target_kind == "abstract" else target_kind
        c.new_class(target, kind, None, _dedupe_ops(target_ops_param or []), "target",
                    near=(adaptee if c.exists(adaptee) else None))
    else:
        c.mark(target, "target")
        c.add_ops(target, target_ops_param)
    if not c.exists(adaptee):
        c.new_class(adaptee, "class", None, _dedupe_ops(adaptee_ops_param or []), "adaptee", near=target)
    else:
        c.mark(adaptee, "adaptee")
        c.add_ops(adaptee, adaptee_ops_param)
    if mode == "class" and ed.p.kind_of(ed.p.find_class(adaptee)) == "interface":
        raise VppError(f"Adapter klasowy: {adaptee} jest interfejsem; w trybie class adaptee musi być klasą.")
    adapter_ops = _adapter_ops(c, target, a.get("operations"))
    c.new_class(adapter, "class", None, adapter_ops, "adapter", near=target)
    c.inherit(adapter, target)
    if mode == "object":
        c.rel("association", adapter, adaptee, source_multiplicity="1", target_multiplicity="1",
              target_role=_lower_first(adaptee))
    else:
        c.rel("generalization", adapter, adaptee)
    for cl in clients:
        ed.p.find_class(cl)
        c.rel("dependency", cl, target, "use")
        c.role(cl, "client")


# ---------------------------------------------------------------------------- Facade
def p_facade(c: _Ctx):
    a, ed = c.a, c.ed
    facade = _str_req(a, "facade", "facade")
    subsystems = _names(_req(a, "subsystems", "facade"), "subsystems", "facade")
    if facade in subsystems:
        raise VppError(f"Fasada: {facade} nie może być jednocześnie fasadą i podsystemem.")
    if c.exists(facade):
        raise VppError(f"Fasada: klasa {facade} już istnieje. Podaj inną nazwę (facade).")
    ops = _op_texts(a.get("operations"), "operations", "facade") or []
    rel_kind = _str_opt(a, "relationship", "facade", "dependency").lower()
    if rel_kind not in ("dependency", "association"):
        raise VppError("Fasada: relationship musi być 'dependency' albo 'association'.")
    clients = _names(a.get("client"), "client", "facade", required=False)
    for cl in clients:
        if cl == facade or cl in subsystems:
            raise VppError(f"Fasada: klient {cl!r} nie może być fasadą ani podsystemem.")
    near = next((s for s in subsystems if c.exists(s)), None)
    c.new_class(facade, "class", None, _dedupe_ops(ops), "facade", near=near)
    for sub in subsystems:
        if c.exists(sub):
            c.mark(sub, "subsystem")
        else:
            c.new_class(sub, "class", None, None, "subsystem", near=facade)
        if rel_kind == "dependency":
            c.rel("dependency", facade, sub, "use")
        else:
            c.rel("association", facade, sub, source_multiplicity="1", target_multiplicity="1",
                  target_role=_lower_first(sub))
    for cl in clients:
        ed.p.find_class(cl)
        c.rel("dependency", cl, facade, "use")
        c.role(cl, "client")


# ---------------------------------------------------------------------------- Decorator
def p_decorator(c: _Ctx):
    a = c.a
    component = _str_req(a, "component", "decorator")
    concrete_components = _names(_req(a, "concrete_components", "decorator"),
                                 "concrete_components", "decorator")
    concrete_decorators = _names(_req(a, "concrete_decorators", "decorator"),
                                 "concrete_decorators", "decorator")
    decorator = _str_opt(a, "decorator", "decorator", f"{component}Decorator")
    if decorator == component or decorator in concrete_components or decorator in concrete_decorators:
        raise VppError(f"Dekorator: nazwa decorator ({decorator}) musi być różna od pozostałych klas wzorca.")
    if c.exists(decorator):
        raise VppError(f"Dekorator: klasa {decorator} już istnieje. Podaj inną nazwę (decorator).")
    if component in concrete_components or component in concrete_decorators:
        raise VppError(f"Dekorator: {component} nie może być jednocześnie komponentem i klasą konkretną.")
    overlap = set(concrete_components) & set(concrete_decorators)
    if overlap:
        raise VppError(f"Dekorator: klasy {sorted(overlap)} nie mogą być jednocześnie komponentami i dekoratorami.")
    component_kind = _str_opt(a, "component_kind", "decorator", "interface").lower().replace("_", " ")
    if component_kind not in ("interface", "abstract class", "abstract", "class"):
        raise VppError("Dekorator: component_kind musi być 'interface', 'abstract class' albo 'class'.")
    component_ops = _op_texts(a.get("component_operations"), "component_operations", "decorator")
    if not c.exists(component):
        kind = "abstract class" if component_kind == "abstract" else component_kind
        near = next((x for x in concrete_components if c.exists(x)), None)
        c.new_class(component, kind, None, _dedupe_ops(component_ops or []), "component", near=near)
    else:
        c.mark(component, "component")
        c.add_ops(component, component_ops)
    c.new_class(decorator, "abstract class", None, None, "decorator", near=component)
    c.inherit(decorator, component)
    c.rel("aggregation", decorator, component, source_multiplicity="1", target_multiplicity="1",
          target_role=_lower_first(component))
    for cc in concrete_components:
        if c.exists(cc):
            c.mark(cc, "concrete_component")
        else:
            c.new_class(cc, "class", None, None, "concrete_component", near=component)
        c.inherit(cc, component)
    for cd in concrete_decorators:
        if c.exists(cd):
            c.mark(cd, "concrete_decorator")
        else:
            c.new_class(cd, "class", None, None, "concrete_decorator", near=decorator)
        c.rel("generalization", cd, decorator)


# ---------------------------------------------------------------------------- Composite
def p_composite(c: _Ctx):
    a = c.a
    component = _str_req(a, "component", "composite")
    leaves = _names(_req(a, "leaves", "composite"), "leaves", "composite")
    composite = _str_opt(a, "composite", "composite", f"{component}Composite")
    if composite == component or composite in leaves:
        raise VppError(f"Kompozyt: nazwa composite ({composite}) musi być różna od komponentu i liści.")
    if c.exists(composite):
        raise VppError(f"Kompozyt: klasa {composite} już istnieje. Podaj inną nazwę (composite).")
    if component in leaves:
        raise VppError(f"Kompozyt: {component} nie może być jednocześnie komponentem i liściem.")
    component_kind = _str_opt(a, "component_kind", "composite", "interface").lower().replace("_", " ")
    if component_kind not in ("interface", "abstract class", "abstract", "class"):
        raise VppError("Kompozyt: component_kind musi być 'interface', 'abstract class' albo 'class'.")
    component_ops = _op_texts(a.get("component_operations"), "component_operations", "composite")
    if not c.exists(component):
        kind = "abstract class" if component_kind == "abstract" else component_kind
        near = next((x for x in leaves if c.exists(x)), None)
        c.new_class(component, kind, None, _dedupe_ops(component_ops or []), "component", near=near)
    else:
        c.mark(component, "component")
        c.add_ops(component, component_ops)
    if a.get("operations") is None:
        if c.lang == "pl":
            ops = [f"+dodajDziecko(dziecko : {component}) : void",
                   f"+usunDziecko(dziecko : {component}) : void",
                   f"+pobierzDziecko(index : int) : {component}"]
        else:
            ops = [f"+addChild(child : {component}) : void",
                   f"+removeChild(child : {component}) : void",
                   f"+getChild(index : int) : {component}"]
    else:
        ops = _op_texts(a.get("operations"), "operations", "composite")
    c.new_class(composite, "class", None, _dedupe_ops(ops), "composite", near=component)
    c.inherit(composite, component)
    c.rel("aggregation", composite, component, source_multiplicity="1", target_multiplicity="0..*",
          target_role=("dzieci" if c.lang == "pl" else "children"))
    for leaf in leaves:
        if c.exists(leaf):
            c.mark(leaf, "leaf")
        else:
            c.new_class(leaf, "class", None, None, "leaf", near=component)
        c.inherit(leaf, component)


# ---------------------------------------------------------------------------- registry
PATTERNS: Dict[str, Tuple[Callable[[_Ctx], None], set, str]] = {
    "singleton": (p_singleton, {"class", "instance_field", "accessor", "drop_parameters"},
                  'Singleton. {"class":"DyspozytorDostaw"}: prywatny konstruktor, statyczne pole -instance i statyczna '
                  'metoda +getInstance(). Opcjonalnie: "instance_field", "accessor", "drop_parameters":true (usuwa z metod '
                  'innych klas parametry typu tej klasy, bo klienci biorą instancję przez getInstance()).'),
    "builder": (p_builder, {"product", "steps", "builder", "concrete_builder", "director", "result_operation",
                            "director_operation", "concrete_constructor", "concrete_attributes", "product_constructor",
                            "product_operations", "mark_product", "clients"},
                'Budowniczy (Builder). {"product":"Zamowienie","builder":"BudowniczyZamowienia",'
                '"concrete_builder":"BudowniczyZamowieniaKlienta","director":"KierownikZamowien",'
                '"steps":["+dodajPozycjeZKoszyka(koszyk : Koszyk) : void","+ustawUwagi(uwagi : String) : void"],'
                '"concrete_constructor":["klient : Klient","adres : Adres"],'
                '"product_constructor":"+Zamowienie(klient : Klient, adresDostawy : Adres)",'
                '"product_operations":["+dodajPozycje(pozycja : PozycjaZamowienia) : void"],"clients":["Klient"]}. '
                'Powstają: interfejs budowniczego (kroki + operacja wyniku), konkretny budowniczy (realizacja, «create» produktu), '
                'kierownik (asocjacja do budowniczego, operacja konstruująca). Opcjonalnie: result_operation, director_operation, '
                'concrete_attributes, mark_product (domyślnie true).'),
    "factory_method": (p_factory_method, {"product", "concrete_products", "creator", "factory_method", "concrete_creators",
                                          "factory_params", "creator_operations"},
                       'Metoda wytwórcza. {"product":"BramkaPlatnosci","concrete_products":["BramkaPlatnosciOnline"],'
                       '"creator":"FabrykaBramek","factory_method":"utworzBramke","concrete_creators":["FabrykaBramekOnline"]}. '
                       'Wytwórca abstrakcyjny z abstrakcyjną metodą wytwórczą i konkretni wytwórcy tworzący konkretne produkty.'),
    "abstract_factory": (p_abstract_factory, {"factory", "products", "families", "clients"},
                         'Fabryka abstrakcyjna. {"factory":"FabrykaPlatnosci","products":[{"name":"BramkaPlatnosci","method":"utworzBramke"},'
                         '{"name":"Platnosc2","method":"utworzPlatnosc"}],"families":[{"name":"FabrykaOnline",'
                         '"products":{"BramkaPlatnosci":"BramkaPlatnosciOnline","Platnosc2":"PlatnoscOnline"}}],"clients":["Zamowienie"]}. '
                         'Brakujące produkty konkretne są tworzone i podpinane do produktu abstrakcyjnego.'),
    "prototype": (p_prototype, {"class", "prototype", "clone_method", "clients"},
                  'Prototyp. {"class":"Zamowienie","prototype":"Prototyp","clone_method":"klonuj","clients":["Klient"]}: '
                  'interfejs z operacją klonowania, klasa go realizuje i dostaje +klonuj().'),
    "adapter": (p_adapter, {"target", "adaptee", "adapter", "mode", "client", "operations", "target_kind",
                            "target_operations", "adaptee_operations"},
                'Adapter. {"target":"Interfejs","adaptee":"StaraKlasa","adapter":"AdapterStarejKlasy","mode":"object",'
                '"operations":["metodaTargetu" albo "+metoda() : void" albo {"metodaTargetu":"nowaMetoda"}],'
                '"client":"Klient"}. Tryb object (domyślny): adapter realizuje/dziedziczy target i ma asocjację do adaptee; '
                'tryb class: adapter dodatkowo dziedziczy adaptee. Bez operations kopiuje metody targetu do adaptera.'),
    "facade": (p_facade, {"facade", "subsystems", "operations", "relationship", "client"},
               'Fasada. {"facade":"FasadaZamowien","subsystems":["Koszyk","Platnosci","Dostawy"],'
               '"operations":["+zlozZamowienie() : void"],"relationship":"dependency","client":"Klient"}. '
               'Tworzy fasadę, podłącza podsystemy zależnością «use» albo asocjacją i opcjonalnie klienta do fasady.'),
    "decorator": (p_decorator, {"component", "concrete_components", "decorator", "concrete_decorators",
                                 "component_kind", "component_operations"},
                  'Dekorator. {"component":"Komponent","concrete_components":["KomponentA"],'
                  '"decorator":"Dekorator","concrete_decorators":["DekoratorA"]}. Abstrakcyjny dekorator '
                  'realizuje/dziedziczy komponent i ma agregację do komponentu; konkretne dekoratory dziedziczą dekorator.'),
    "composite": (p_composite, {"component", "leaves", "composite", "component_kind", "component_operations",
                                 "operations"},
                  'Kompozyt. {"component":"Komponent","leaves":["LiscA","LiscB"],"composite":"Kompozyt",'
                  '"operations":["+dodajDziecko(dziecko : Komponent) : void"]}. Kompozyt realizuje/dziedziczy '
                  'komponent, ma agregację 0..* do komponentu oraz operacje zarządzania dziećmi (domyślne dodaj/usun/pobierz).'),
}

ALIASES = {"budowniczy": "builder", "metoda_wytworcza": "factory_method", "factory": "abstract_factory",
           "fabryka_abstrakcyjna": "abstract_factory", "prototyp": "prototype",
           "fasada": "facade", "dekorator": "decorator", "kompozyt": "composite"}


def pattern_key(name: str) -> str:
    k = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    k = ALIASES.get(k, k)
    if k not in PATTERNS:
        raise VppError(f"Nieznany wzorzec {name!r}. Dostępne: {', '.join(PATTERNS)}.")
    return k


def describe_patterns() -> Dict[str, Any]:
    return {k: {"opis": v[2], "parametry": sorted(v[1] | COMMON)} for k, v in PATTERNS.items()}


def apply_pattern(ed: Editor, name: str, params: Dict[str, Any]) -> List[str]:
    key = pattern_key(name)
    fn, allowed, _doc = PATTERNS[key]
    params = dict(params or {})
    unknown = set(params) - allowed - COMMON
    if unknown:
        raise VppError(f"Wzorzec {key}: nieznane parametry {sorted(unknown)}. Dozwolone: {sorted(allowed | COMMON)}.")
    c = _Ctx(ed, params)
    fn(c)
    out = list(c.log)
    fd = params.get("fragment_diagram")
    if fd:
        classes = list(c.parts)
        for extra in params.get("fragment_context") or []:
            if extra not in classes:
                classes.append(extra)
        out.append(ed.add_class_diagram(fd, folder=params.get("fragment_folder")))
        out.append(ed.add_to_diagram(fd, classes, True, route=True))
    out.append("Role we wzorcu: " + "; ".join(c.roles))
    return out
