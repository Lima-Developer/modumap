"""Extract structural facts from Python source using only the stdlib ``ast`` module.

The analysed code is parsed, never imported or executed.
"""

from __future__ import annotations

import ast
import hashlib
import re

from modumap.extract.facts import FileFacts, ImportRec, SymbolFacts, Usage

_DOTTED_STRING = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
_BANNER = re.compile(r"^#\s*(?:[-=#*~_]{2,}\s*)?.*[-=#*~_]{5,}\s*$|^#\s*[-=#*~_]{5,}")
_BANNER_TITLE = re.compile(r"^#+|[-=#*~_]{2,}")
_LOGGER_FACTORIES = ("getLogger", "get_logger", "getlogger")
_BRANCH_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.ExceptHandler,
    ast.IfExp,
    ast.Assert,
    ast.match_case,
)


def dotted(node: ast.AST) -> str | None:
    """Return ``a.b.c`` for Name/Attribute chains, otherwise None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "super":
        parts.append("super()")
        return ".".join(reversed(parts))
    return None


def annotation_names(node: ast.AST | None) -> list[str]:
    """Collect dotted names referenced by a type annotation (including string annotations)."""
    if node is None:
        return []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            parsed = ast.parse(node.value, mode="eval")
        except SyntaxError:
            return []
        return annotation_names(parsed.body)
    names: list[str] = []
    name = dotted(node)
    if name:
        return [name]
    for child in ast.iter_child_nodes(node):
        names.extend(annotation_names(child))
    return names


def _primary_type(names: list[str]) -> str:
    skip = {"None", "Optional", "Union", "list", "dict", "set", "tuple", "type", "Any", "typing.Optional"}
    for n in names:
        if n not in skip and not n.startswith("typing."):
            return n
    return ""


def complexity(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, _BRANCH_NODES):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            score += 1 + len(child.ifs)
    return score


def _first_line_doc(node: ast.AST) -> str:
    try:
        doc = ast.get_docstring(node)  # type: ignore[arg-type]
    except TypeError:
        return ""
    if not doc:
        return ""
    return doc.strip().splitlines()[0][:200]


class _BodyVisitor(ast.NodeVisitor):
    """Collect usages inside a function or class body, ignoring plain local variables."""

    def __init__(self, sym: SymbolFacts, local_names: set[str]):
        self.sym = sym
        self.locals = set(local_names)
        self.attr_types: dict[str, str] = {}

    # ---- helpers -------------------------------------------------------
    def _add(self, expr: str, line: int, kind: str) -> None:
        head = expr.split(".", 1)[0]
        if head in self.locals and head not in self.sym.local_types and head not in ("self", "cls"):
            return
        self.sym.usages.append(Usage(expr=expr, line=line, kind=kind))

    def _bind_target(self, target: ast.AST) -> None:
        for n in ast.walk(target):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                self.locals.add(n.id)

    def _add_annotation(self, ann: ast.AST | None, line: int) -> list[str]:
        names = annotation_names(ann)
        for n in names:
            self._add(n, line, "type")
        return names

    # ---- visitors ------------------------------------------------------
    def visit_Call(self, node: ast.Call) -> None:
        name = dotted(node.func)
        if name:
            self._add(name, node.lineno, "call")
        else:
            self.visit(node.func)
        for arg in node.args:
            self.visit(arg)
        for kw in node.keywords:
            self.visit(kw.value)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        name = dotted(node)
        if name and isinstance(node.ctx, ast.Load):
            self._add(name, node.lineno, "ref")
        elif not name:
            self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self._add(node.id, node.lineno, "ref")
        else:
            self.locals.add(node.id)

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        for target in node.targets:
            self._handle_target(target, node.value, None)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        names = self._add_annotation(node.annotation, node.lineno)
        if node.value is not None:
            self.visit(node.value)
        self._handle_target(node.target, node.value, _primary_type(names))

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self.visit(node.value)
        if isinstance(node.target, ast.Name):
            self._add(node.target.id, node.lineno, "ref")
        else:
            self.visit(node.target)

    def _handle_target(self, target: ast.AST, value: ast.AST | None, ann_type: str | None) -> None:
        value_type = ""
        if ann_type:
            value_type = "T:" + ann_type
        elif isinstance(value, ast.Call):
            callee = dotted(value.func)
            if callee:
                value_type = "C:" + callee
        elif isinstance(value, ast.Name) and value.id in self.sym.local_types:
            value_type = self.sym.local_types[value.id]

        if isinstance(target, ast.Name):
            self.locals.add(target.id)
            if value_type:
                self.sym.local_types[target.id] = value_type
        elif (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id in ("self", "cls")
            and value_type
        ):
            self.attr_types[target.attr] = value_type
        elif isinstance(target, (ast.Tuple, ast.List)):
            self._bind_target(target)
        else:
            self.visit(target)

    def visit_For(self, node: ast.For | ast.AsyncFor) -> None:
        self.visit(node.iter)
        self._bind_target(node.target)
        for stmt in node.body + node.orelse:
            self.visit(stmt)

    visit_AsyncFor = visit_For

    def visit_With(self, node: ast.With | ast.AsyncWith) -> None:
        for item in node.items:
            self.visit(item.context_expr)
            if item.optional_vars is not None:
                self._bind_target(item.optional_vars)
                if isinstance(item.optional_vars, ast.Name) and isinstance(item.context_expr, ast.Call):
                    callee = dotted(item.context_expr.func)
                    if callee:
                        self.sym.local_types.setdefault(item.optional_vars.id, "C:" + callee)
        for stmt in node.body:
            self.visit(stmt)

    visit_AsyncWith = visit_With

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is not None:
            self.visit(node.type)
        if node.name:
            self.locals.add(node.name)
        for stmt in node.body:
            self.visit(stmt)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self.locals.add(node.target.id)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self._bind_target(node.target)
        self.visit(node.iter)
        for cond in node.ifs:
            self.visit(cond)

    def _visit_comp(self, node: ast.AST) -> None:
        for gen in node.generators:  # type: ignore[attr-defined]
            self.visit_comprehension(gen)
        for field_name in ("elt", "key", "value"):
            child = getattr(node, field_name, None)
            if child is not None:
                self.visit(child)

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = _visit_comp

    def visit_Global(self, node: ast.Global) -> None:
        for name in node.names:
            self.locals.discard(name)
            self._add(name, node.lineno, "ref")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.locals.update(node.names)

    def _visit_nested_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> None:
        args = node.args
        for a in args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]:
            if a is not None:
                self.locals.add(a.arg)
                if a.annotation is not None:
                    self._add_annotation(a.annotation, node.lineno)
        for default in args.defaults + [d for d in args.kw_defaults if d is not None]:
            self.visit(default)
        if isinstance(node, ast.Lambda):
            self.visit(node.body)
            return
        self.locals.add(node.name)
        for dec in node.decorator_list:
            self.visit(dec)
        for stmt in node.body:
            self.visit(stmt)

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = _visit_nested_function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.locals.add(node.name)
        for base in node.bases:
            self.visit(base)
        for stmt in node.body:
            self.visit(stmt)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.locals.discard((alias.asname or alias.name).split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.locals.discard(alias.asname or alias.name)


class FileExtractor:
    def __init__(self, module: str, rel: str, source: str, sha: str, is_package: bool):
        self.facts = FileFacts(module=module, rel=rel, sha=sha, loc=source.count("\n") + 1)
        self.source = source
        self.is_package = is_package

    # ---- entry ---------------------------------------------------------
    def run(self) -> FileFacts:
        try:
            tree = ast.parse(self.source)
        except (SyntaxError, ValueError) as exc:
            self.facts.error = f"{type(exc).__name__}: {exc}"[:300]
            return self.facts
        self.facts.doc = _first_line_doc(tree)
        self._collect_sections()
        self._collect_strings(tree)
        self._module_body(tree.body)
        return self.facts

    def _collect_sections(self) -> None:
        """Find top-level comment banners such as ``# ---- Tools ----`` used to separate sections."""
        lines = self.source.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            if _BANNER.match(line):
                title = _BANNER_TITLE.sub("", line).strip()
                j = i + 1
                while j < len(lines) and lines[j].startswith("#"):
                    if _BANNER.match(lines[j]):
                        j += 1
                        break
                    text = lines[j].lstrip("#").strip()
                    if text and not title:
                        title = text
                    j += 1
                self.facts.sections.append((i + 1, title[:120]))
                i = j
            else:
                i += 1

    def _collect_strings(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if 3 < len(value) < 200 and _DOTTED_STRING.match(value):
                    self.facts.string_refs.append((value, getattr(node, "lineno", 0)))

    # ---- module level --------------------------------------------------
    def _record_import(self, node: ast.Import | ast.ImportFrom, scope: str) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                self.facts.imports.append(ImportRec("import", alias.name, None, bound, 0, node.lineno, scope))
                if alias.asname is None and "." in alias.name:
                    # "import a.b" binds "a" but also makes "a.b" reachable
                    pass
        else:
            for alias in node.names:
                self.facts.imports.append(
                    ImportRec(
                        "from",
                        node.module or "",
                        alias.name,
                        alias.asname or alias.name,
                        node.level,
                        node.lineno,
                        scope,
                    )
                )

    def _module_body(self, body: list[ast.stmt]) -> None:
        for stmt in body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                self._record_import(stmt, "")
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._function(stmt, parent="")
            elif isinstance(stmt, ast.ClassDef):
                self._class(stmt, prefix="")
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                self._module_assign(stmt)
            elif isinstance(stmt, ast.If) and self._is_main_guard(stmt.test):
                self.facts.has_main_guard = True
                self._module_statement(stmt)
            elif isinstance(stmt, (ast.If, ast.Try)) or type(stmt).__name__ == "TryStar":
                # defs/imports nested in module-level if/try blocks are still module-level
                test = getattr(stmt, "test", None)
                if test is not None:
                    self._module_usage_expr(test)
                blocks = [stmt.body, getattr(stmt, "orelse", []), getattr(stmt, "finalbody", [])]
                for handler in getattr(stmt, "handlers", []):
                    blocks.append(handler.body)
                for block in blocks:
                    self._module_body(block)
            else:
                self._module_statement(stmt)

    @staticmethod
    def _is_main_guard(test: ast.AST) -> bool:
        return (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Name)
            and test.left.id == "__name__"
            and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in test.comparators)
        )

    def _module_usage_expr(self, node: ast.AST) -> None:
        holder = SymbolFacts(qualname="<module>", name="<module>", kind="module", line=1, def_line=1, end_line=1)
        visitor = _BodyVisitor(holder, set())
        visitor.visit(node)
        self.facts.module_usages.extend(holder.usages)

    def _module_statement(self, stmt: ast.stmt) -> None:
        for node in ast.walk(stmt):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                self._record_import(node, "")
        self._module_usage_expr(stmt)

    def _module_assign(self, stmt: ast.Assign | ast.AnnAssign) -> None:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        value = stmt.value
        if names == ["__all__"] and isinstance(value, (ast.List, ast.Tuple)):
            self.facts.exports = [
                e.value for e in value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)
            ]
            return
        names = [n for n in names if not (n.startswith("__") and n.endswith("__"))]
        if not names:
            self._module_usage_expr(stmt)
            return
        for name in names:
            sym = SymbolFacts(
                qualname=name,
                name=name,
                kind="variable",
                line=stmt.lineno,
                def_line=stmt.lineno,
                end_line=getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno,
            )
            visitor = _BodyVisitor(sym, set())
            if isinstance(stmt, ast.AnnAssign):
                ann = annotation_names(stmt.annotation)
                for n in ann:
                    sym.usages.append(Usage(n, stmt.lineno, "type"))
                if _primary_type(ann):
                    sym.var_type = "T:" + _primary_type(ann)
            if value is not None:
                visitor.visit(value)
                if isinstance(value, ast.Call):
                    callee = dotted(value.func)
                    if callee:
                        sym.var_type = sym.var_type or "C:" + callee
                        if callee.rsplit(".", 1)[-1] in _LOGGER_FACTORIES:
                            sym.replicable = True
            self.facts.symbols.append(sym)

    # ---- definitions ---------------------------------------------------
    def _decorators(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, sym: SymbolFacts, visitor: _BodyVisitor
    ) -> None:
        for dec in node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            name = dotted(target)
            arg = ""
            if isinstance(dec, ast.Call):
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                    arg = dec.args[0].value
                for a in dec.args:
                    visitor.visit(a)
                for kw in dec.keywords:
                    if not arg and kw.arg in ("uri", "path", "name") and isinstance(kw.value, ast.Constant):
                        arg = str(kw.value.value)
                    visitor.visit(kw.value)
            if name:
                sym.decorators.append(name)
                sym.decorator_args.append(arg[:200])
                sym.usages.append(Usage(name, dec.lineno, "decorator"))

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, parent: str) -> SymbolFacts:
        qual = f"{parent}.{node.name}" if parent else node.name
        start = min([d.lineno for d in node.decorator_list] + [node.lineno])
        sym = SymbolFacts(
            qualname=qual,
            name=node.name,
            kind="method" if parent else "function",
            line=start,
            def_line=node.lineno,
            end_line=node.end_lineno or node.lineno,
            complexity=complexity(node),
            is_async=isinstance(node, ast.AsyncFunctionDef),
            doc=_first_line_doc(node),
            parent=parent,
        )
        args = node.args
        all_args = args.posonlyargs + args.args + args.kwonlyargs
        sym.params = len([a for a in all_args if a.arg not in ("self", "cls")]) + bool(args.vararg) + bool(args.kwarg)
        local_names = {a.arg for a in all_args} | {a.arg for a in (args.vararg, args.kwarg) if a}
        visitor = _BodyVisitor(sym, local_names)
        self._decorators(node, sym, visitor)
        for a in all_args + [x for x in (args.vararg, args.kwarg) if x]:
            names = annotation_names(a.annotation)
            for n in names:
                sym.usages.append(Usage(n, node.lineno, "type"))
            primary = _primary_type(names)
            if primary:
                sym.local_types[a.arg] = "T:" + primary
        for default in args.defaults + [d for d in args.kw_defaults if d is not None]:
            visitor.visit(default)
        ret = annotation_names(node.returns)
        for n in ret:
            sym.usages.append(Usage(n, node.lineno, "type"))
        sym.returns = _primary_type(ret)
        body = node.body
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
            body = body[1:]
        for stmt in body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                self._record_import(stmt, qual)
            for inner in ast.walk(stmt):
                if inner is not stmt and isinstance(inner, (ast.Import, ast.ImportFrom)):
                    self._record_import(inner, qual)
            visitor.visit(stmt)
        self.facts.symbols.append(sym)
        sym._self_attrs = visitor.attr_types  # type: ignore[attr-defined]
        return sym

    def _class(self, node: ast.ClassDef, prefix: str) -> None:
        qual = f"{prefix}.{node.name}" if prefix else node.name
        start = min([d.lineno for d in node.decorator_list] + [node.lineno])
        sym = SymbolFacts(
            qualname=qual,
            name=node.name,
            kind="class",
            line=start,
            def_line=node.lineno,
            end_line=node.end_lineno or node.lineno,
            complexity=1,
            doc=_first_line_doc(node),
        )
        visitor = _BodyVisitor(sym, set())
        self._decorators(node, sym, visitor)
        for base in node.bases:
            name = dotted(base)
            if name:
                sym.bases.append(name)
                sym.usages.append(Usage(name, node.lineno, "base"))
            else:
                visitor.visit(base)
        for kw in node.keywords:
            visitor.visit(kw.value)
        self.facts.symbols.append(sym)
        methods: list[SymbolFacts] = []
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                methods.append(self._function(stmt, parent=qual))
            elif isinstance(stmt, ast.ClassDef):
                self._class(stmt, prefix=qual)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                names = annotation_names(stmt.annotation)
                for n in names:
                    sym.usages.append(Usage(n, stmt.lineno, "type"))
                primary = _primary_type(names)
                if primary:
                    sym.attr_types[stmt.target.id] = "T:" + primary
                if stmt.value is not None:
                    visitor.visit(stmt.value)
            elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
                self._record_import(stmt, qual)
            elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                continue
            else:
                visitor.visit(stmt)
        for m in methods:
            for attr, typ in getattr(m, "_self_attrs", {}).items():
                sym.attr_types.setdefault(attr, typ)
        sym.complexity = sum(m.complexity for m in methods) or 1


def extract(module: str, rel: str, data: bytes, is_package: bool = False) -> FileFacts:
    sha = hashlib.sha256(data).hexdigest()
    source = data.decode("utf-8", errors="replace")
    return FileExtractor(module, rel, source, sha, is_package).run()
