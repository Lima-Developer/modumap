"""Resolve names across files and build the relationship graph.

Resolution is static and best-effort. Every edge records a confidence:
``resolved`` (followed imports/definitions), ``inferred`` (through type annotations or
constructor assignments) or ``ambiguous`` (unique method-name match on an untyped receiver).
"""

from __future__ import annotations

import builtins
import sys
from collections import defaultdict
from dataclasses import dataclass

from modumap.extract.facts import FileFacts, ImportRec, SymbolFacts
from modumap.extract.plugins import detect_entrypoint
from modumap.graph.model import Graph, Node
from modumap.scanner import SourceFile

BUILTINS = frozenset(dir(builtins))
STDLIB = frozenset(getattr(sys, "stdlib_module_names", ()))
MAX_DEPTH = 10
GENERIC_METHODS = frozenset(
    {
        "get", "set", "run", "close", "open", "read", "write", "update", "delete", "create", "list", "add",
        "remove", "send", "start", "stop", "execute", "query", "load", "save", "format", "json", "items",
        "keys", "values", "append", "extend", "join", "split", "strip", "copy", "call", "process", "handle",
        "validate", "parse", "dump", "dumps", "loads", "info", "debug", "warning", "error", "exception",
        "post", "put", "patch", "fetch", "build", "render", "reset", "clear", "pop", "submit", "status",
        "model_dump", "model_validate", "to_dict", "from_dict", "setup", "teardown",
    }
)  # fmt: skip


@dataclass
class Target:
    kind: str  # module | symbol | external | builtin | unknown
    id: str = ""
    confidence: str = "resolved"
    via_var: str = ""
    binding: str = ""


UNKNOWN = Target("unknown")


class _ModuleCtx:
    def __init__(self, sf: SourceFile, facts: FileFacts):
        self.sf = sf
        self.facts = facts
        self.name = sf.module
        self.symbols: dict[str, SymbolFacts] = {s.qualname: s for s in facts.symbols}
        self.top: set[str] = {s.qualname for s in facts.symbols if "." not in s.qualname}
        self.bindings: dict[str, str] = {}
        self.local_bindings: dict[str, dict[str, str]] = defaultdict(dict)
        self.ext: set[str] = set()
        self.import_targets: dict[str, str] = {}  # bound name -> absolute path


class Resolver:
    def __init__(self, files: list[tuple[SourceFile, FileFacts]]):
        self.mods: dict[str, _ModuleCtx] = {}
        self.alias: dict[str, str] = {}
        for sf, facts in files:
            self.mods[sf.module] = _ModuleCtx(sf, facts)
        for sf, _ in files:
            self.alias.setdefault(sf.module, sf.module)
        for sf, _ in files:
            for a in sf.aliases:
                self.alias.setdefault(a, sf.module)
        self.method_index: dict[str, list[str]] = defaultdict(list)
        for ctx in self.mods.values():
            for s in ctx.facts.symbols:
                if s.kind == "method":
                    self.method_index[s.name].append(f"{ctx.name}:{s.qualname}")
        for ctx in self.mods.values():
            self._bind_imports(ctx)

    # ---- imports -------------------------------------------------------
    def absolute_import(self, ctx: _ModuleCtx, rec: ImportRec) -> str | None:
        if rec.kind == "import":
            if rec.alias == rec.module.split(".")[0]:
                return rec.alias
            return rec.module
        if rec.level == 0:
            base = rec.module
        else:
            pkg = ctx.name.split(".")
            if not ctx.sf.is_package:
                pkg = pkg[:-1]
            drop = rec.level - 1
            if drop > len(pkg):
                return None
            pkg = pkg[: len(pkg) - drop] if drop else pkg
            base = ".".join(pkg + ([rec.module] if rec.module else []))
        return f"{base}.{rec.name}" if base else rec.name

    def import_module_path(self, ctx: _ModuleCtx, rec: ImportRec) -> str | None:
        """The module a statement actually executes (no re-export following)."""
        path = self.absolute_import(ctx, rec)
        if path is None:
            return None
        if rec.kind == "import":
            path = rec.module
        mod, _ = self.longest_module(path)
        return mod

    def _bind_imports(self, ctx: _ModuleCtx) -> None:
        for rec in ctx.facts.imports:
            if rec.kind == "from" and rec.name == "*":
                base = self.absolute_import(ctx, ImportRec("from", rec.module, "x", "x", rec.level, 0, ""))
                base = base.rsplit(".", 1)[0] if base else None
                mod, rest = self.longest_module(base or "")
                if mod and not rest:
                    target = self.mods[mod]
                    names = target.facts.exports or [n for n in target.top if not n.startswith("_")]
                    table = ctx.bindings if not rec.scope else ctx.local_bindings[rec.scope]
                    for n in names:
                        table.setdefault(n, f"{mod}.{n}")
                continue
            path = self.absolute_import(ctx, rec)
            if not path:
                continue
            if rec.scope:
                ctx.local_bindings[rec.scope][rec.alias] = path
            else:
                ctx.bindings[rec.alias] = path
                ctx.import_targets[rec.alias] = path
                mod, _ = self.longest_module(path)
                if mod is None:
                    ctx.ext.add(path.split(".")[0])

    def longest_module(self, path: str) -> tuple[str | None, list[str]]:
        if not path:
            return None, []
        parts = path.split(".")
        for i in range(len(parts), 0, -1):
            prefix = ".".join(parts[:i])
            if prefix in self.alias:
                return self.alias[prefix], parts[i:]
        return None, parts

    # ---- path resolution -----------------------------------------------
    def resolve_path(self, path: str, depth: int = 0) -> Target:
        if depth > MAX_DEPTH or not path:
            return UNKNOWN
        mod, rest = self.longest_module(path)
        if mod is None:
            return Target("external", "ext:" + path.split(".")[0])
        if not rest:
            return Target("module", mod)
        return self._member_of_module(mod, rest, depth)

    def _member_of_module(self, mod: str, rest: list[str], depth: int) -> Target:
        ctx = self.mods[mod]
        first = rest[0]
        if first in ctx.top:
            sym = ctx.symbols[first]
            if len(rest) == 1:
                return Target("symbol", f"{mod}:{first}")
            return self._member_of_symbol(ctx, sym, rest[1:], depth, "resolved")
        if first in ctx.bindings and depth < MAX_DEPTH:
            return self.resolve_path(".".join([ctx.bindings[first], *rest[1:]]), depth + 1)
        return UNKNOWN

    def _member_of_symbol(self, ctx: _ModuleCtx, sym: SymbolFacts, rest: list[str], depth: int, conf: str) -> Target:
        sid = f"{ctx.name}:{sym.qualname}"
        if sym.kind == "class":
            found = self._member_of_class(ctx, sym, rest, depth, conf)
            return found if found.kind != "unknown" else Target("symbol", sid, conf)
        if sym.kind == "variable":
            typ = self._type_of(ctx, sym.var_type, depth)
            if typ:
                found = self._member_of_class(typ[0], typ[1], rest, depth + 1, "inferred")
                if found.kind == "symbol":
                    found.via_var = sid
                    return found
        return Target("symbol", sid, conf)

    def _member_of_class(
        self, ctx: _ModuleCtx, cls: SymbolFacts, rest: list[str], depth: int, conf: str, seen: set[str] | None = None
    ) -> Target:
        if depth > MAX_DEPTH:
            return UNKNOWN
        seen = seen or set()
        key = f"{ctx.name}:{cls.qualname}"
        if key in seen:
            return UNKNOWN
        seen.add(key)
        name = rest[0]
        qual = f"{cls.qualname}.{name}"
        member = ctx.symbols.get(qual)
        if member is not None:
            if member.kind == "class" and len(rest) > 1:
                return self._member_of_class(ctx, member, rest[1:], depth + 1, conf, seen)
            return Target("symbol", f"{ctx.name}:{qual}", conf)
        if name in cls.attr_types:
            typ = self._type_of(ctx, cls.attr_types[name], depth)
            if typ:
                if len(rest) == 1:
                    return Target("symbol", f"{typ[0].name}:{typ[1].qualname}", "inferred")
                return self._member_of_class(typ[0], typ[1], rest[1:], depth + 1, "inferred", seen)
            return UNKNOWN
        for base in cls.bases:
            bt = self.resolve_in_scope(ctx, base, None, depth + 1)
            base_cls = self._class_of(bt)
            if base_cls:
                found = self._member_of_class(base_cls[0], base_cls[1], rest, depth + 1, conf, seen)
                if found.kind == "symbol":
                    return found
        return UNKNOWN

    def _class_of(self, target: Target) -> tuple[_ModuleCtx, SymbolFacts] | None:
        if target.kind != "symbol":
            return None
        mod, qual = target.id.split(":", 1)
        ctx = self.mods.get(mod)
        sym = ctx.symbols.get(qual) if ctx else None
        if ctx and sym and sym.kind == "class":
            return ctx, sym
        return None

    def _type_of(self, ctx: _ModuleCtx, type_expr: str, depth: int) -> tuple[_ModuleCtx, SymbolFacts] | None:
        if not type_expr or depth > MAX_DEPTH:
            return None
        mode, _, expr = type_expr.partition(":")
        target = self.resolve_in_scope(ctx, expr, None, depth + 1)
        if target.kind != "symbol":
            return None
        mod, qual = target.id.split(":", 1)
        tctx = self.mods[mod]
        sym = tctx.symbols.get(qual)
        if sym is None:
            return None
        if sym.kind == "class":
            return tctx, sym
        if mode == "C" and sym.kind in ("function", "method") and sym.returns:
            return self._type_of(tctx, "T:" + sym.returns, depth + 1)
        return None

    def resolve_in_scope(self, ctx: _ModuleCtx, expr: str, sym: SymbolFacts | None, depth: int = 0) -> Target:
        if depth > MAX_DEPTH or not expr:
            return UNKNOWN
        parts = expr.split(".")
        head = parts[0]
        if sym is not None:
            cls = ctx.symbols.get(sym.parent) if sym.parent else None
            if head in ("self", "cls"):
                if cls is None or len(parts) == 1:
                    return UNKNOWN
                return self._member_of_class(ctx, cls, parts[1:], depth, "resolved")
            if head == "super()":
                if cls is None or len(parts) == 1:
                    return UNKNOWN
                for base in cls.bases:
                    base_cls = self._class_of(self.resolve_in_scope(ctx, base, None, depth + 1))
                    if base_cls:
                        found = self._member_of_class(base_cls[0], base_cls[1], parts[1:], depth + 1, "resolved")
                        if found.kind == "symbol":
                            return found
                return UNKNOWN
            if head in sym.local_types:
                if len(parts) == 1:
                    return UNKNOWN
                typ = self._type_of(ctx, sym.local_types[head], depth)
                if typ:
                    return self._member_of_class(typ[0], typ[1], parts[1:], depth + 1, "inferred")
                return UNKNOWN
            for scope in (sym.qualname, sym.parent):
                table = ctx.local_bindings.get(scope) if scope else None
                if table and head in table:
                    return self.resolve_path(".".join([table[head], *parts[1:]]), depth + 1)
        if head in ctx.top:
            return self._member_of_module(ctx.name, parts, depth)
        if head in ctx.bindings:
            found = self.resolve_path(".".join([ctx.bindings[head], *parts[1:]]), depth + 1)
            return Target(found.kind, found.id, found.confidence, found.via_var, binding=head)
        if head in BUILTINS:
            return Target("builtin")
        return UNKNOWN

    def guess_method(self, expr: str) -> Target:
        parts = expr.split(".")
        if len(parts) < 2 or parts[0] in ("self", "cls"):
            return UNKNOWN
        name = parts[-1]
        if name in GENERIC_METHODS or name.startswith("__") or len(name) < 5:
            return UNKNOWN
        candidates = self.method_index.get(name, [])
        if len(candidates) == 1:
            return Target("symbol", candidates[0], "ambiguous")
        return UNKNOWN


_EDGE_FOR_USAGE = {
    "call": "calls",
    "ref": "references",
    "type": "uses_type",
    "base": "inherits",
    "decorator": "decorated_by",
}


def build_graph(files: list[tuple[SourceFile, FileFacts]]) -> Graph:
    resolver = Resolver(files)
    g = Graph()

    # nodes
    for ctx in resolver.mods.values():
        sf, facts = ctx.sf, ctx.facts
        g.add_node(
            Node(
                id=ctx.name,
                kind="module",
                name=ctx.name.rsplit(".", 1)[-1],
                module=ctx.name,
                file=sf.rel,
                line=1,
                end_line=facts.loc,
                loc=facts.loc,
                doc=facts.doc,
                is_test=sf.is_test,
                extra={
                    "is_package": sf.is_package,
                    "has_main_guard": facts.has_main_guard,
                    "exports": facts.exports,
                    "aliases": list(sf.aliases),
                    **({"error": facts.error} if facts.error else {}),
                },
            )
        )
        for s in facts.symbols:
            sid = f"{ctx.name}:{s.qualname}"
            parent = f"{ctx.name}:{s.parent}" if s.parent else ctx.name
            entry = None
            if s.kind in ("function", "method", "class"):
                entry = detect_entrypoint(s, ctx.ext, sf.is_test, facts.has_main_guard)
            g.add_node(
                Node(
                    id=sid,
                    kind=s.kind,
                    name=s.name,
                    module=ctx.name,
                    qualname=s.qualname,
                    file=sf.rel,
                    line=s.line,
                    end_line=s.end_line,
                    loc=s.loc,
                    complexity=s.complexity,
                    params=s.params,
                    doc=s.doc,
                    is_test=sf.is_test,
                    is_async=s.is_async,
                    is_private=s.name.startswith("_") and not s.name.endswith("__"),
                    parent=parent,
                    decorators=list(s.decorators),
                    entrypoint=entry,
                    replicable=s.replicable,
                    extra={"def_line": s.def_line, **_section_of(facts, s.line)},
                )
            )
            g.add_edge(parent, sid, "contains")

    # module imports
    externals: set[str] = set()
    for ctx in resolver.mods.values():
        for rec in ctx.facts.imports:
            if rec.kind == "from" and rec.name == "*":
                path = resolver.absolute_import(ctx, ImportRec("from", rec.module, "x", "x", rec.level, 0, ""))
                path = path.rsplit(".", 1)[0] if path else None
            else:
                path = resolver.absolute_import(ctx, rec)
                if rec.kind == "import":
                    path = rec.module
            if not path:
                continue
            mod, _ = resolver.longest_module(path)
            if mod is None and rec.kind == "from" and rec.level == 0:
                mod, _ = resolver.longest_module(rec.module)
            etype = "imports" if not rec.scope else "imports_lazy"
            if mod is not None:
                if mod != ctx.name:
                    g.add_edge(ctx.name, mod, etype, rec.line)
            elif rec.level == 0:
                top = (rec.module or path).split(".")[0]
                ext_id = "ext:" + top
                if top not in externals:
                    externals.add(top)
                    g.add_node(Node(id=ext_id, kind="external", name=top, stdlib=top in STDLIB))
                g.add_edge(ctx.name, ext_id, etype, rec.line)

    # symbol usages
    for ctx in resolver.mods.values():
        for s in ctx.facts.symbols:
            sid = f"{ctx.name}:{s.qualname}"
            node = g.nodes[sid]
            bindings: set[str] = set()
            exts: set[str] = set()
            for u in s.usages:
                target = resolver.resolve_in_scope(ctx, u.expr, s)
                if target.kind == "unknown" and u.kind == "call":
                    target = resolver.guess_method(u.expr)
                if target.binding:
                    bindings.add(target.binding)
                if target.kind == "external":
                    exts.add(target.id[4:])
                elif target.kind in ("symbol", "module"):
                    _add_usage_edge(g, sid, target, u.kind, u.line)
            node.uses_bindings = sorted(bindings)
            node.externals = sorted(exts)
        for u in ctx.facts.module_usages:
            target = resolver.resolve_in_scope(ctx, u.expr, None)
            if target.kind in ("symbol", "module"):
                _add_usage_edge(g, ctx.name, target, u.kind, u.line)

    # dotted string references (e.g. mock.patch targets)
    for ctx in resolver.mods.values():
        grouped: dict[str, list[int]] = defaultdict(list)
        for text, line in ctx.facts.string_refs:
            grouped[text].append(line)
        for text, lines in grouped.items():
            mod, rest = resolver.longest_module(text)
            if mod is None or not rest:
                continue
            target = (
                resolver._member_of_module(mod, rest, 0)
                if rest[0] in resolver.mods[mod].top or rest[0] in resolver.mods[mod].bindings
                else UNKNOWN
            )
            g.string_refs.append(
                {
                    "file": ctx.sf.rel,
                    "module": ctx.name,
                    "line": lines[0],
                    "lines": sorted(set(lines))[:50],
                    "count": len(lines),
                    "text": text,
                    "target_module": mod,
                    "name": rest[0],
                    "suffix": ".".join(rest[1:]),
                    "defined": rest[0] in resolver.mods[mod].top,
                    "target": target.id if target.kind == "symbol" else "",
                    "is_test": ctx.sf.is_test,
                }
            )

    g.meta["import_bindings"] = {
        ctx.name: [
            {"alias": r.alias, "kind": r.kind, "module": r.module, "name": r.name, "level": r.level, "line": r.line}
            for r in ctx.facts.imports
            if not r.scope
        ]
        for ctx in resolver.mods.values()
    }
    return g


def _section_of(facts: FileFacts, line: int) -> dict:
    idx, title = -1, ""
    for i, (sline, stitle) in enumerate(facts.sections):
        if sline < line:
            idx, title = i, stitle
        else:
            break
    if idx < 0:
        return {}
    return {"section": idx, "section_title": title} if title else {"section": idx}


def _add_usage_edge(g: Graph, source: str, target: Target, usage_kind: str, line: int) -> None:
    if target.id == source or target.id not in g.nodes:
        return
    tnode = g.nodes[target.id]
    snode = g.nodes[source]
    etype = _EDGE_FOR_USAGE[usage_kind]
    if etype in ("references", "calls") and tnode.kind == "variable":
        etype = "reads_global"
    if snode.is_test and not tnode.is_test:
        etype = "tests"
    # a method referencing its own class is structural noise
    if snode.kind == "method" and snode.parent == target.id:
        return
    g.add_edge(source, target.id, etype, line, target.confidence)
    if target.via_var and target.via_var != source and target.via_var in g.nodes:
        g.add_edge(source, target.via_var, "tests" if snode.is_test else "reads_global", line, "resolved")
