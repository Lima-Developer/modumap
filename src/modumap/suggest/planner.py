"""Build a step-by-step modularization plan. The plan is a suggestion only: no file is modified.

Outline:
  1. pick files to split (god files, or low-cohesion non-layer files);
  2. give every unit in those files a target module (context x layer), helpers follow their users;
  3. move shared state that moved units still need out of the origin into a kernel module, so the
     origin (composition root) can import the new modules without circular imports;
  4. simulate the post-move import graph and report cycles;
  5. derive import rewrites, ``mock.patch`` target updates, affected tests and validation commands;
  6. order the steps leaf-first and estimate the health score after the plan.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx

from modumap.analysis.clustering import KERNEL_ID, unit_dependencies, unit_id, units_of
from modumap.analysis.metrics import SMALL_FILE_LOC, is_layer_module
from modumap.config import Config
from modumap.graph.model import DEPENDENCY_EDGES, Graph, Node

LAYER_DIRS = frozenset(
    {"services", "service", "models", "model", "schemas", "domain", "repositories", "repository", "adapters",
     "api", "routes", "routers", "tools", "handlers", "controllers", "views", "infrastructure", "infra",
     "application", "core", "resources", "commands", "tasks", "prompts", "queries", "clients"}
)  # fmt: skip
ENTRY_LAYER = {"tool": "tools", "resource": "resources", "prompt": "prompts", "route": "routes",
               "command": "commands", "task": "tasks"}  # fmt: skip
LAYER_PRIORITY = ["tools", "resources", "prompts", "routes", "commands", "tasks", "services", "models", "helpers"]
KERNEL_NAMES_REGISTRY = ["server", "core", "bootstrap", "kernel"]
KERNEL_NAMES_PLAIN = ["core", "shared", "kernel", "common_core"]


@dataclass
class Target:
    module: str
    file: str
    context: str
    layer: str
    new: bool
    units: list[str] = field(default_factory=list)
    origin: set[str] = field(default_factory=set)


def _snake(text: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z]+", "_", text).strip("_").lower()
    if not s or s[0].isdigit():
        s = "m_" + s
    return s


class Planner:
    def __init__(self, graph: Graph, contexts: dict, cfg: Config):
        self.g = graph
        self.ctx = contexts
        self.cfg = cfg
        self.ctx_by_id = {c["id"]: c for c in contexts.get("contexts", [])}
        self.dom_by_id = {d["id"]: d for d in contexts.get("domains", [])}
        self.files = {f["module"]: f for f in contexts.get("files", [])}
        self.modules = {m.id: m for m in graph.modules()}
        self.alias: dict[str, str] = {}
        for m in self.modules.values():
            for a in m.extra.get("aliases", [m.id]):
                self.alias.setdefault(a, m.id)
        self.units = {u.id: u for u in units_of(graph)}
        self.deps, self.users = unit_dependencies(graph, set(self.units))
        self.root_prefix = self._primary_root()
        self.loc: dict[str, str] = {u: self.units[u].module for u in self.units}
        self.targets: dict[str, Target] = {}
        self.moves: dict[str, str] = {}  # unit -> target module
        self.warnings: list[str] = []
        self.observations: list[dict] = []

    # ---- helpers -------------------------------------------------------
    def _primary_root(self) -> str:
        roots: Counter = Counter()
        for m in self.modules.values():
            if m.is_test:
                continue
            rel = m.file[:-3] if m.file.endswith(".py") else m.file
            if rel.endswith("/__init__"):
                rel = rel[: -len("/__init__")]
            suffix = m.id.replace(".", "/")
            if rel.endswith(suffix):
                roots[rel[: -len(suffix)].rstrip("/")] += max(m.loc, 1)
        return roots.most_common(1)[0][0] if roots else ""

    def file_of(self, module: str) -> str:
        if module in self.modules:
            return self.modules[module].file
        path = module.replace(".", "/") + ".py"
        return f"{self.root_prefix}/{path}" if self.root_prefix else path

    def _top_packages(self) -> set[str]:
        return {m.split(".")[0] for m in self.modules if "." in m and not self.modules[m].is_test}

    def strategy(self) -> str:
        if self.cfg.plan_strategy in ("layered", "by-context"):
            return self.cfg.plan_strategy
        layered = len(self._top_packages() & LAYER_DIRS)
        return "layered" if layered >= 1 else "by-context"

    def _free_module(self, candidates: list[str]) -> str:
        taken = set(self.modules) | {t for t in self.targets}
        for name in candidates:
            if name not in taken and not any(m.startswith(name + ".") for m in taken):
                return name
        n = 2
        while f"{candidates[0]}{n}" in taken:
            n += 1
        return f"{candidates[0]}{n}"

    # ---- 1. candidates -------------------------------------------------
    def split_candidates(self) -> list[str]:
        out = []
        for mod, f in self.files.items():
            if not f["composition"] or f["is_layer"]:
                if f["is_layer"] and f["contexts"] >= 3 and f["loc"] >= 150:
                    self.observations.append(
                        {
                            "kind": "layer_mixed",
                            "module": mod,
                            "file": f["file"],
                            "message": f"{f['file']} é um módulo de camada ({mod.split('.')[-1]}) com "
                            f"{f['contexts']} contextos. Manter como camada é aceitável; dividir por contexto "
                            "só se ele continuar crescendo.",
                        }
                    )
                continue
            if f["is_god"] or (f["loc"] >= 150 and f["cohesion"] < 0.7 and f["contexts"] >= 2):
                out.append(mod)
            elif f["contexts"] >= 2 and f["loc"] >= 150:
                self._misplaced(mod)
        return sorted(out, key=lambda m: -self.files[m]["god_score"])

    def _misplaced(self, mod: str) -> None:
        dominant = self.modules[mod].context
        for u in self.units.values():
            if u.module != mod or u.context in (dominant, KERNEL_ID, ""):
                continue
            neighbours = self.deps.get(u.id, set()) | self.users.get(u.id, set())
            same_file_ties = sum(1 for d in neighbours if self.loc[d] == mod)
            if same_file_ties == 0 and u.loc >= 10:
                self.observations.append(
                    {
                        "kind": "misplaced",
                        "unit": u.id,
                        "module": mod,
                        "file": u.file,
                        "context": u.context,
                        "message": f"{u.qualname} ({u.file}:{u.line}) pertence a "
                        f"'{self._label(u.context)}', não a '{self._label(dominant)}', e não depende do "
                        "resto do arquivo.",
                    }
                )

    def _label(self, ctx_id: str) -> str:
        c = self.ctx_by_id.get(ctx_id)
        return c["label"] if c else ctx_id

    # ---- 2. targets ----------------------------------------------------
    def _unit_layer(self, u: Node) -> str | None:
        if u.entrypoint and u.entrypoint.get("kind") in ENTRY_LAYER:
            return ENTRY_LAYER[u.entrypoint["kind"]]
        if u.kind == "class":
            if "pydantic" in u.externals or any(d.endswith("dataclass") for d in u.decorators):
                return "models"
            if re.search(r"(Service|Client|Repository|Gateway|Adapter|Provider)$", u.name):
                return "services"
        return None

    def _context_module_name(self, ctx_id: str, layer: str) -> tuple[list[str], str]:
        """Package path and module name for a context inside a layer."""
        c = self.ctx_by_id.get(ctx_id, {"id": ctx_id})
        dom = self.dom_by_id.get(c.get("domain", ""), {"contexts": [ctx_id], "id": ""})
        slug = c["id"]
        layer_words = {layer, layer.rstrip("s")}
        package: list[str] = []
        if len(dom.get("contexts", [])) > 1:
            dslug = dom["id"][2:] if dom["id"].startswith("d-") else dom["id"]
            if slug.startswith(dslug + "-"):
                slug = slug[len(dslug) + 1 :]
            package = [_snake(dslug)]
        words = [w for w in slug.split("-") if w not in layer_words] or slug.split("-")
        return package, _snake("_".join(words))

    def _target_for(self, ctx_id: str, layer: str, origin: str) -> Target:
        strategy = self.strategy()
        if ctx_id == KERNEL_ID:
            name = self.kernel_module_name(origin)
            module = name
        else:
            package, name = self._context_module_name(ctx_id, layer)
            if strategy == "layered":
                module = ".".join([layer, *package, name])
            else:
                module = ".".join([*package, name, layer]) if package or name else layer
            origin_pkg = origin.rsplit(".", 1)[0] if "." in origin else ""
            if origin_pkg and not module.startswith(origin_pkg + "."):
                module = f"{origin_pkg}.{module}"
        if module not in self.targets:
            existing = module in self.modules
            if existing and self.modules[module].context != ctx_id:
                module = self._free_module([module + "_" + layer, module + "_mod"])
                existing = False
            self.targets[module] = Target(module, self.file_of(module), ctx_id, layer, not existing)
        return self.targets[module]

    def kernel_module_name(self, origin: str) -> str:
        if getattr(self, "_kernel_name", None):
            return self._kernel_name
        has_registry = any(
            u.entrypoint and u.entrypoint.get("registry") for u in self.units.values() if u.module == origin
        )
        names = KERNEL_NAMES_REGISTRY if has_registry else KERNEL_NAMES_PLAIN
        origin_pkg = origin.rsplit(".", 1)[0] + "." if "." in origin else ""
        self._kernel_name = self._free_module([origin_pkg + n for n in names])
        return self._kernel_name

    def assign_targets(self, origins: list[str]) -> None:
        for origin in origins:
            members = [u for u in self.units.values() if u.module == origin]
            stay: set[str] = set()
            for u in members:
                ep = u.entrypoint or {}
                if ep.get("kind") == "main" or u.context == KERNEL_ID:
                    stay.add(u.id)
            # first pass: units with an intrinsic layer
            layer_of: dict[str, str] = {}
            for u in members:
                if u.id in stay:
                    continue
                layer = self._unit_layer(u)
                if layer:
                    layer_of[u.id] = layer
            # helpers follow their users (fixpoint), otherwise the context's main layer in this file
            ctx_layers: dict[str, Counter] = defaultdict(Counter)
            for uid, layer in layer_of.items():
                ctx_layers[self.units[uid].context][layer] += self.units[uid].loc
            pending = [u for u in members if u.id not in stay and u.id not in layer_of]
            for _ in range(5):
                progressed = False
                for u in pending:
                    if u.id in layer_of:
                        continue
                    user_layers = Counter(
                        layer_of[x]
                        for x in self.users.get(u.id, ())
                        if x in layer_of and self.units[x].context == u.context
                    )
                    if user_layers:
                        layer_of[u.id] = user_layers.most_common(1)[0][0]
                        progressed = True
                if not progressed:
                    break
            file_layers: Counter = Counter()
            for c in ctx_layers.values():
                file_layers.update(c)
            for u in pending:
                if u.id in layer_of:
                    continue
                any_users = Counter(layer_of[x] for x in self.users.get(u.id, ()) if x in layer_of)
                common = ctx_layers.get(u.context)
                if common:
                    layer_of[u.id] = common.most_common(1)[0][0]
                elif any_users:
                    layer_of[u.id] = any_users.most_common(1)[0][0]
                elif file_layers:
                    layer_of[u.id] = file_layers.most_common(1)[0][0]
                else:
                    layer_of[u.id] = "helpers"
            for uid, layer in sorted(layer_of.items()):
                u = self.units[uid]
                target = self._target_for(u.context, layer, origin)
                target.units.append(uid)
                target.origin.add(origin)
                self.moves[uid] = target.module
                self.loc[uid] = target.module

    # ---- 3. kernel extraction ------------------------------------------
    def extract_kernel(self, origins: list[str]) -> list[str]:
        moved_kernel: list[str] = []
        for origin in origins:
            staying = {u for u in self.units if self.units[u].module == origin and u not in self.moves}
            needed: set[str] = set()
            for uid in self.moves:
                if self.units[uid].module != origin:
                    continue
                for d in self.deps.get(uid, ()):
                    if d in staying and not self.units[d].replicable:
                        needed.add(d)
            frontier = list(needed)
            while frontier:
                cur = frontier.pop()
                for d in self.deps.get(cur, ()):
                    if d in staying and d not in needed:
                        needed.add(d)
                        frontier.append(d)
            if not needed:
                continue
            target = self._target_for(KERNEL_ID, "kernel", origin)
            target.layer = "kernel"
            for uid in sorted(needed, key=lambda x: self.units[x].line):
                target.units.append(uid)
                target.origin.add(origin)
                self.moves[uid] = target.module
                self.loc[uid] = target.module
                moved_kernel.append(uid)
        return moved_kernel

    # ---- 4. simulation -------------------------------------------------
    def simulate_imports(self, origins: list[str]) -> tuple[nx.DiGraph, list[list[str]]]:
        dg = nx.DiGraph()
        affected = set(origins) | set(self.targets)
        for e in self.g.edges.values():
            if e.type != "imports":
                continue
            s, t = self.modules.get(e.source), self.modules.get(e.target)
            if not s or not t or s.is_test or t.is_test:
                continue
            if t.id in origins:
                continue  # rewritten below from actual usages
            if s.id in origins:
                dg.add_edge(s.id, t.id)  # conservative: origin keeps its external imports
            elif s.id not in affected:
                dg.add_edge(s.id, t.id)
        for uid in self.units:
            src = self.loc[uid]
            for d in self.deps.get(uid, ()):
                dst = self.loc[d]
                if dst != src:
                    dg.add_edge(src, dst)
        # module-level code of untouched modules that uses units of an origin
        for m in self.modules.values():
            if m.is_test or m.id in affected:
                continue
            for e in self.g.out_edges(m.id, DEPENDENCY_EDGES):
                tu = unit_id(self.g, e.target)
                if tu in self.loc and self.loc[tu] != m.id:
                    dg.add_edge(m.id, self.loc[tu])
        for t in self.targets.values():
            for origin in t.origin:
                if t.layer != "kernel" and any((self.units[u].entrypoint or {}).get("on_import") for u in t.units):
                    dg.add_edge(origin, t.module)  # registration import
        cycles = [sorted(c) for c in nx.strongly_connected_components(dg) if len(c) > 1 and set(c) & affected]
        return dg, cycles

    # ---- 5. rewrites ---------------------------------------------------
    def _abs_import(self, module: str, rec: dict) -> str:
        if rec["level"] == 0:
            return rec["module"]
        node = self.modules.get(module)
        pkg = module.split(".")
        if not (node and node.extra.get("is_package")):
            pkg = pkg[:-1]
        drop = rec["level"] - 1
        pkg = pkg[: len(pkg) - drop] if drop else pkg
        return ".".join(pkg + ([rec["module"]] if rec["module"] else []))

    def _canonical(self, path: str) -> tuple[str | None, list[str]]:
        parts = path.split(".")
        for i in range(len(parts), 0, -1):
            prefix = ".".join(parts[:i])
            if prefix in self.alias:
                return self.alias[prefix], parts[i:]
        return None, parts

    def import_statement(self, origin: str, rec: dict) -> tuple[str, str, bool]:
        """Rebuild an origin import as an absolute statement. Returns (source module, text, is_internal)."""
        base = self._abs_import(origin, rec)
        mod, _ = self._canonical(base)
        if rec["kind"] == "import":
            text = f"import {rec['module']}" + (
                f" as {rec['alias']}" if rec["alias"] != rec["module"].split(".")[0] else ""
            )
            return rec["module"], text, mod is not None
        name = rec["name"] + (f" as {rec['alias']}" if rec["alias"] != rec["name"] else "")
        return base, name, mod is not None

    def header_for(self, target: Target) -> str:
        stdlib: set[str] = set()
        third: dict[str, set[str]] = defaultdict(set)
        local: dict[str, set[str]] = defaultdict(set)
        plain_imports: dict[str, set[str]] = {"stdlib": set(), "third": set(), "local": set()}
        needs_logger = False
        ext_nodes = {n.name: n for n in self.g.nodes.values() if n.kind == "external"}
        moved_here = set(target.units)
        for uid in target.units:
            u = self.units[uid]
            origin_recs = {r["alias"]: r for r in self.g.meta.get("import_bindings", {}).get(u.module, [])}
            for b in u.uses_bindings:
                rec = origin_recs.get(b)
                if not rec:
                    continue
                src, text, internal = self.import_statement(u.module, rec)
                top = src.split(".")[0]
                is_std = top in ext_nodes and ext_nodes[top].stdlib
                if rec["kind"] == "import":
                    plain_imports["local" if internal else "stdlib" if is_std else "third"].add(text)
                elif internal:
                    local[src].add(text)
                elif is_std:
                    stdlib.add(f"from {src} import {text}")
                else:
                    third[src].add(text)
            for d in self.deps.get(uid, ()):
                if d in moved_here:
                    continue
                dn = self.units[d]
                if dn.module == u.module or d in self.moves:
                    local[self.loc[d]].add(dn.name)
            for e in self.g.out_edges(uid, ("reads_global", "calls")):
                tn = self.g.nodes.get(e.target)
                if tn and tn.replicable and tn.module == u.module:
                    needs_logger = True
        lines: list[str] = []
        std_lines = sorted(plain_imports["stdlib"] | stdlib | ({"import logging"} if needs_logger else set()))
        if std_lines:
            lines += std_lines + [""]
        third_lines = sorted(plain_imports["third"]) + [_from_line(m, n) for m, n in sorted(third.items())]
        if third_lines:
            lines += third_lines + [""]
        local_lines = sorted(plain_imports["local"]) + [
            _from_line(m, n) for m, n in sorted(local.items()) if m != target.module
        ]
        if local_lines:
            lines += local_lines + [""]
        if needs_logger:
            lines += ["logger = logging.getLogger(__name__)", ""]
        return "\n".join(lines).rstrip() + "\n"

    def importer_updates(self, unit_ids: set[str]) -> tuple[list[dict], list[dict]]:
        """Import statements and ``module.attr`` usages elsewhere that point at moved units."""
        by_origin: dict[str, dict[str, str]] = defaultdict(dict)
        for uid in unit_ids:
            u = self.units[uid]
            by_origin[u.module][u.name] = self.loc[uid]
        stmt_updates: list[dict] = []
        attr_updates: list[dict] = []
        for mod_id, recs in self.g.meta.get("import_bindings", {}).items():
            m = self.modules.get(mod_id)
            if not m or mod_id in by_origin:
                continue
            for rec in recs:
                base = self._abs_import(mod_id, rec)
                if rec["kind"] == "from":
                    origin, rest = self._canonical(base)
                    if origin in by_origin and not rest and rec["name"] in by_origin[origin]:
                        new_mod = by_origin[origin][rec["name"]]
                        stmt_updates.append(
                            {
                                "file": m.file,
                                "line": rec["line"],
                                "before": f"from {'.' * rec['level'] + rec['module']} import {rec['name']}",
                                "after": f"from {new_mod} import {rec['name']}",
                                "is_test": m.is_test,
                            }
                        )
                else:
                    origin, rest = self._canonical(rec["module"])
                    if origin in by_origin and not rest:
                        alias = rec["alias"]
                        for e in self._edges_from_module(mod_id):
                            tu = unit_id(self.g, e.target)
                            tn = self.units.get(tu)
                            if tu in unit_ids and tn and tn.module == origin:
                                attr_updates.append(
                                    {
                                        "file": m.file,
                                        "lines": e.lines,
                                        "before": f"{alias}.{tn.name}",
                                        "after": f"{self.loc[tu]}.{tn.name}",
                                        "is_test": m.is_test,
                                    }
                                )
        return _dedupe(stmt_updates, ("file", "line", "after")), _dedupe(attr_updates, ("file", "before"))

    def _edges_from_module(self, mod_id: str):
        ids = {mod_id} | {n.id for n in self.g.nodes.values() if n.module == mod_id}
        for e in self.g.edges.values():
            if e.source in ids and e.type in (*DEPENDENCY_EDGES, "tests"):
                yield e

    def _uses_name(self, uid: str, name: str, origin: str) -> bool:
        ids = {uid} | {n.id for n in self.g.nodes.values() if n.parent == uid}
        for i in ids:
            node = self.g.nodes[i]
            if name in node.uses_bindings:
                return True
            for e in self.g.out_edges(i, DEPENDENCY_EDGES):
                t = self.g.nodes.get(e.target)
                if t is not None and t.module == origin and t.qualname.split(".")[0] == name:
                    return True
        return self.units[uid].name == name

    def _enclosing(self, module: str, line: int) -> Node | None:
        best = None
        for n in self._by_module.get(module, []):
            if n.line <= line <= n.end_line and (best is None or n.loc < best.loc):
                best = n
        return best

    def _exercised_units(self, node: Node) -> set[str]:
        ids = {node.id} | ({node.parent} if node.kind == "method" else set())
        out: set[str] = set()
        for i in ids:
            for e in self.g.out_edges(i, ("tests", *DEPENDENCY_EDGES)):
                out.add(unit_id(self.g, e.target))
        # patched names are often looked up one call deeper (tool -> helper -> patched service)
        for u in list(out):
            out |= self.deps.get(u, set())
        return out

    def plan_patches(self, origins: list[str]) -> None:
        """Assign every ``mock.patch("origin.name")`` occurrence to the module(s) where the name will be looked up.

        A test that exercises ``create_order`` and patches ``main.OrderService`` must patch
        ``<module of create_order>.OrderService`` after the move.
        """
        self._by_module: dict[str, list[Node]] = defaultdict(list)
        for n in self.g.nodes.values():
            if n.kind in ("function", "method", "class"):
                self._by_module[n.module].append(n)
        self.patch_plan: list[dict] = []
        origin_set = set(origins)
        for ref in self.g.string_refs:
            origin = ref["target_module"]
            if origin not in origin_set:
                continue
            name = ref["name"]
            consumers = {u for u in self.units if self.units[u].module == origin and self._uses_name(u, name, origin)}
            moved_consumers = {u for u in consumers if u in self.moves}
            if not moved_consumers:
                continue
            suffix = ("." + ref["suffix"]) if ref.get("suffix") else ""
            buckets: dict[tuple[str, ...], dict] = {}
            for line in ref.get("lines", [ref["line"]]):
                enclosing = self._enclosing(ref["module"], line)
                exercised = self._exercised_units(enclosing) if enclosing else set()
                hit = consumers & exercised
                chosen = hit or consumers
                targets = tuple(sorted({self.loc[u] for u in chosen}))
                if targets == (origin,):
                    continue
                bucket = buckets.setdefault(targets, {"lines": [], "units": set(), "precise": bool(hit)})
                bucket["lines"].append(line)
                bucket["units"] |= {u for u in chosen if u in self.moves}
                bucket["precise"] = bucket["precise"] and bool(hit)
            for targets, b in buckets.items():
                self.patch_plan.append(
                    {
                        "file": ref["file"],
                        "lines": sorted(b["lines"]),
                        "count": len(b["lines"]),
                        "before": ref["text"],
                        "after": [f"{t}.{name}{suffix}" for t in targets],
                        "units": sorted(b["units"]),
                        "precise": b["precise"],
                        "is_test": ref["is_test"],
                    }
                )

    def patch_updates(self, unit_ids: set[str], origins: set[str]) -> list[dict]:
        out = []
        for p in getattr(self, "patch_plan", []):
            if set(p["units"]) & unit_ids and not (set(p["units"]) - unit_ids and min(p["units"]) not in unit_ids):
                out.append({k: v for k, v in p.items() if k != "units"})
        return sorted(out, key=lambda r: (r["file"], r["before"], r["lines"][0]))

    def affected_tests(self, unit_ids: set[str]) -> list[str]:
        files: set[str] = set()
        ids = set(unit_ids) | {n.id for n in self.g.nodes.values() if n.kind == "method" and n.parent in unit_ids}
        for e in self.g.edges.values():
            if e.type == "tests" and e.target in ids:
                files.add(self.g.nodes[e.source].file)
        for ref in self.g.string_refs:
            if ref["is_test"] and ref["target"] in ids:
                files.add(ref["file"])
        return sorted(files)

    # ---- 6. assemble -----------------------------------------------------
    def build(self) -> dict:
        origins = self.split_candidates()
        strategy = self.strategy()
        base = {
            "strategy": strategy,
            "root_prefix": self.root_prefix,
            "origins": origins,
            "observations": self.observations,
        }
        if not origins:
            return {
                **base,
                "targets": [],
                "moves": [],
                "steps": [],
                "warnings": [],
                "after": None,
                "summary": {"files_to_split": 0, "new_modules": 0, "moves": 0, "steps": 0},
            }
        self.assign_targets(origins)
        kernel_units = self.extract_kernel(origins)
        self.plan_patches(origins)
        dg, cycles = self.simulate_imports(origins)
        for cyc in cycles:
            self.warnings.append(
                "Ciclo de import previsto após o plano: "
                + " → ".join(cyc + [cyc[0]])
                + ". Considere um import tardio (dentro da função) ou mover o símbolo compartilhado."
            )

        steps: list[dict] = []
        test_cmd = "pytest"
        steps.append(
            {
                "kind": "prepare",
                "title": "Preparar a base",
                "description": "Garanta a suíte verde e registre a nota atual antes de mover qualquer código.",
                "create": self._package_inits(),
                "validate": [test_cmd, "modumap analyze"],
            }
        )

        if kernel_units:
            kt = self.targets[self.loc[kernel_units[0]]]
            steps.append(self._move_step(kt, set(kt.units), "kernel", origins))

        # leaf-first ordering by context (targets of one context move together; cycles are condensed)
        movable = [t for t in self.targets.values() if t.layer != "kernel"]
        by_ctx: dict[str, list[str]] = defaultdict(list)
        for t in movable:
            by_ctx[t.context].append(t.module)
        tg = nx.DiGraph()
        tg.add_nodes_from(by_ctx)
        for t in movable:
            for uid in t.units:
                for d in self.deps.get(uid, ()):
                    dst = self.targets.get(self.loc[d])
                    if dst is not None and dst.layer != "kernel" and dst.context != t.context:
                        tg.add_edge(t.context, dst.context)
        cond = nx.condensation(tg)
        for comp in reversed(list(nx.topological_sort(cond))):
            ctxs = sorted(cond.nodes[comp]["members"])
            group = sorted(m for c in ctxs for m in by_ctx[c])
            units: set[str] = set()
            for m in group:
                units |= set(self.targets[m].units)
            steps.append(self._move_step(None, units, "move", origins, modules=group))

        all_moved = set(self.moves)
        stmt, attr = self.importer_updates(all_moved)
        steps.append(
            {
                "kind": "cleanup",
                "title": "Remover reexports temporários e consolidar",
                "description": "Com todos os imports apontando para os novos módulos, remova os reexports de "
                "compatibilidade das origens. Mantenha apenas os imports de registro (efeito colateral) "
                "e rode a suíte completa.",
                "origin_changes": [{"file": self.file_of(o), "action": "remove_reexports"} for o in origins],
                "import_updates": stmt,
                "attr_updates": attr,
                "validate": [test_cmd, "modumap analyze"],
            }
        )
        for i, s in enumerate(steps, start=1):
            s["n"] = i

        targets = []
        for t in sorted(self.targets.values(), key=lambda t: t.module):
            targets.append(
                {
                    "module": t.module,
                    "file": t.file,
                    "context": t.context,
                    "layer": t.layer,
                    "new": t.new,
                    "units": sorted(t.units, key=lambda u: (self.units[u].module, self.units[u].line)),
                    "loc": sum(self.units[u].loc for u in t.units),
                    "origins": sorted(t.origin),
                }
            )
        moves = [
            {
                "unit": uid,
                "name": self.units[uid].qualname,
                "kind": self.units[uid].kind,
                "context": self.units[uid].context,
                "from_module": self.units[uid].module,
                "from_file": self.units[uid].file,
                "lines": [self.units[uid].line, self.units[uid].end_line],
                "loc": self.units[uid].loc,
                "to_module": tgt,
                "to_file": self.file_of(tgt),
            }
            for uid, tgt in sorted(
                self.moves.items(), key=lambda kv: (self.units[kv[0]].module, self.units[kv[0]].line)
            )
        ]
        after = self._after(origins, len(cycles))
        return {
            **base,
            "kernel_module": getattr(self, "_kernel_name", None),
            "targets": targets,
            "moves": moves,
            "steps": steps,
            "warnings": self.warnings,
            "predicted_cycles": cycles,
            "after": after,
            "summary": {
                "files_to_split": len(origins),
                "new_modules": len([t for t in targets if t["new"]]),
                "moves": len(moves),
                "moved_loc": sum(m["loc"] for m in moves),
                "steps": len(steps),
                "tests_touched": len(
                    {
                        u["file"]
                        for s in steps
                        for u in s.get("patch_updates", []) + s.get("import_updates", [])
                        if u.get("is_test")
                    }
                ),
            },
        }

    def _move_step(
        self, target: Target | None, units: set[str], kind: str, origins: list[str], modules: list[str] | None = None
    ) -> dict:
        modules = modules or ([target.module] if target else [])
        tlist = [self.targets[m] for m in modules]
        ctx_ids = sorted({t.context for t in tlist})
        origin_files = sorted({self.file_of(o) for t in tlist for o in t.origin})
        stmt, attr = self.importer_updates(units)
        patches = self.patch_updates(units, set(origins))
        tests = sorted(set(self.affected_tests(units)) | {p["file"] for p in patches if p.get("is_test")})
        registration = []
        reexports = []
        for t in tlist:
            if any((self.units[u].entrypoint or {}).get("on_import") for u in t.units):
                registration.append(f"import {t.module}  # noqa: F401  (registra os entrypoints no import)")
            externally_used = sorted(
                {
                    self.units[u].name
                    for u in t.units
                    if any(self.g.nodes[x].module not in t.origin for x in self._dependents_nodes(u))
                    or any(
                        r["name"] == self.units[u].name for r in self.g.string_refs if r["target_module"] in t.origin
                    )
                }
            )
            staying_users = sorted(
                {self.units[u].name for u in t.units for x in self.users.get(u, ()) if self.loc[x] in t.origin}
            )
            keep = sorted(set(externally_used) | set(staying_users))
            if keep:
                reexports.append(
                    _from_line(t.module, set(keep)) + "  # compat temporária"
                    if kind != "kernel"
                    else _from_line(t.module, set(keep))
                )
        if kind == "kernel":
            title = f"Extrair estado compartilhado para {tlist[0].file}"
            description = (
                "Os símbolos abaixo ficam na origem hoje, mas os módulos novos dependem deles. Movê-los para um "
                "módulo próprio evita import circular: a origem passa a importar daqui, e os novos módulos também."
            )
        else:
            labels = ", ".join(self._label(c) for c in ctx_ids)
            title = f"Mover {labels} → " + ", ".join(t.file for t in tlist)
            description = (
                f"Cria {'o módulo' if len(tlist) == 1 else 'os módulos'} do contexto {labels} e move as unidades "
                "listadas (linhas do arquivo original). Os helpers seguem quem os usa."
            )
        return {
            "kind": kind,
            "title": title,
            "description": description,
            "contexts": ctx_ids,
            "create": [t.file for t in tlist if t.new],
            "modules": [
                {
                    "module": t.module,
                    "file": t.file,
                    "layer": t.layer,
                    "header": self.header_for(t),
                    "units": [
                        {
                            "id": u,
                            "name": self.units[u].qualname,
                            "kind": self.units[u].kind,
                            "from_file": self.units[u].file,
                            "lines": [self.units[u].line, self.units[u].end_line],
                            "loc": self.units[u].loc,
                            "entrypoint": (self.units[u].entrypoint or {}).get("kind", ""),
                        }
                        for u in sorted(t.units, key=lambda x: (self.units[x].module, self.units[x].line))
                    ],
                }
                for t in tlist
            ],
            "origin_files": origin_files,
            "origin_changes": [
                {"file": f, "remove": sum(len(t.units) for t in tlist), "add": registration + reexports}
                for f in origin_files
            ],
            "import_updates": stmt,
            "attr_updates": attr,
            "patch_updates": patches,
            "tests": tests,
            "validate": ([f"pytest {' '.join(tests)}"] if tests else ["pytest"])
            + [f'python -c "import {o}"' for o in sorted({o for t in tlist for o in t.origin})],
            "loc": sum(self.units[u].loc for u in units),
            "risks": self._risks(units, tests),
        }

    def _package_inits(self) -> list[str]:
        inits: set[str] = set()
        for t in self.targets.values():
            parts = t.module.split(".")
            for i in range(1, len(parts)):
                pkg = ".".join(parts[:i])
                if pkg not in self.modules:
                    path = pkg.replace(".", "/") + "/__init__.py"
                    inits.add(f"{self.root_prefix}/{path}" if self.root_prefix else path)
        return sorted(inits)

    def _dependents_nodes(self, uid: str) -> set[str]:
        ids = {uid} | {n.id for n in self.g.nodes.values() if n.parent == uid}
        out: set[str] = set()
        for e in self.g.edges.values():
            if e.target in ids and e.type in (*DEPENDENCY_EDGES, "tests"):
                out.add(e.source)
        return {x for x in out if x in self.g.nodes}

    def _risks(self, units: set[str], tests: list[str]) -> list[str]:
        risks = []
        if not tests:
            risks.append("Nenhum teste cobre estas unidades. Valide manualmente ou escreva um teste antes de mover.")
        globals_written = [
            self.units[u].name
            for u in units
            if self.units[u].kind == "variable"
            and self.units[u].name.startswith("_")
            and any(self.loc[x] != self.loc[u] for x in self.users.get(u, ()))
        ]
        if globals_written:
            risks.append(
                "Variáveis de módulo usadas a partir de outro módulo: "
                + ", ".join(sorted(globals_written))
                + ". Se forem reatribuídas (global), importe o módulo e acesse via atributo em vez de "
                "`from x import nome`."
            )
        ambiguous = [e for u in units for e in self.g.out_edges(u) if e.confidence == "ambiguous"]
        if ambiguous:
            risks.append(f"{len(ambiguous)} relação(ões) inferidas por nome de método. Confira os imports gerados.")
        return risks

    def _after(self, origins: list[str], n_cycles: int) -> dict:
        loc_of: dict[str, int] = defaultdict(int)
        comp: dict[str, Counter] = defaultdict(Counter)
        for uid, u in self.units.items():
            m = self.loc[uid]
            comp[m][u.context] += max(u.loc, 1)
        for f in self.files.values():
            loc_of[f["module"]] = f["loc"]
        for uid, tgt in self.moves.items():
            u = self.units[uid]
            loc_of[u.module] -= u.loc
            loc_of[tgt] += u.loc
        for t in self.targets.values():
            loc_of[t.module] += 8  # header estimate
        files = []
        for mod, loc in loc_of.items():
            c = comp.get(mod, Counter())
            total = sum(c.values())
            cohesion = max(c.values()) / total if total else 1.0
            n_ctx = sum(1 for v in c.values() if total and v / total >= 0.05)
            layer = is_layer_module(mod)
            god = (
                (not layer)
                and loc >= self.cfg.god_file_loc
                and ((n_ctx >= 3 and cohesion < 0.6) or (loc >= 2 * self.cfg.god_file_loc and n_ctx >= 2))
            )
            files.append(
                {
                    "module": mod,
                    "file": self.file_of(mod),
                    "loc": max(loc, 0),
                    "cohesion": round(cohesion, 3),
                    "contexts": n_ctx,
                    "is_god": god,
                    "has_units": bool(total),
                    "new": mod in self.targets and self.targets[mod].new,
                }
            )
        scored = [f for f in files if f["has_units"]]
        scored_loc = sum(f["loc"] for f in scored) or 1
        total_loc = sum(f["loc"] for f in files) or 1
        alignment = sum(f["cohesion"] * f["loc"] for f in scored) / scored_loc
        god_share = sum(f["loc"] for f in files if f["is_god"]) / total_loc
        size = sum(f["loc"] for f in files if f["loc"] <= SMALL_FILE_LOC) / total_loc
        metrics = self.ctx.get("metrics", {})
        cross = metrics.get("cross_ratio", 0.0)
        before_cycles = len(metrics.get("cycles", []))
        acyclic = 1 - min(1.0, (before_cycles + n_cycles) / 5)
        parts = {
            "alignment": round(40 * alignment, 1),
            "god_files": round(20 * (1 - god_share), 1),
            "coupling": round(20 * (1 - cross), 1),
            "cycles": round(10 * acyclic, 1),
            "file_size": round(10 * size, 1),
        }
        return {
            "score": round(sum(parts.values())),
            "score_parts": parts,
            "alignment": round(alignment, 3),
            "god_share": round(god_share, 3),
            "files": sorted(files, key=lambda f: f["module"]),
        }


def _from_line(module: str, names: set[str]) -> str:
    ordered = sorted(names, key=lambda n: (n.lower(), n))
    one = f"from {module} import {', '.join(ordered)}"
    if len(one) <= 100:
        return one
    body = "".join(f"    {n},\n" for n in ordered)
    return f"from {module} import (\n{body})"


def _dedupe(items: list[dict], keys: tuple[str, ...]) -> list[dict]:
    seen, out = set(), []
    for it in items:
        k = tuple(str(it.get(x)) for x in keys)
        if k not in seen:
            seen.add(k)
            out.append(it)
    return sorted(out, key=lambda r: (r["file"], str(r.get("line", r.get("lines", "")))))


def build_plan(graph: Graph, contexts: dict, cfg: Config) -> dict:
    return Planner(graph, contexts, cfg).build()
