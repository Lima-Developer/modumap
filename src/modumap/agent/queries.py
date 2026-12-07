"""Queries over the generated artifacts. Every function returns plain dicts (JSON-friendly)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict, deque
from pathlib import Path

import networkx as nx

from modumap.agent.search import SearchIndex
from modumap.graph.model import DEPENDENCY_EDGES, Graph, Node

USE_EDGES = (*DEPENDENCY_EDGES, "tests")


class ArtifactsMissing(FileNotFoundError):
    pass


class Workspace:
    def __init__(self, out_dir: Path):
        self.out_dir = out_dir
        path = out_dir / "graph.json"
        if not path.is_file():
            raise ArtifactsMissing(str(out_dir))
        self.graph = Graph.from_dict(json.loads(path.read_text("utf-8")))
        self.contexts = json.loads((out_dir / "contexts.json").read_text("utf-8"))
        plan_path = out_dir / "plan.json"
        self.plan = json.loads(plan_path.read_text("utf-8")) if plan_path.is_file() else {}
        self.ctx_by_id = {c["id"]: c for c in self.contexts.get("contexts", [])}
        self._index: SearchIndex | None = None

    # ---- helpers -------------------------------------------------------
    @property
    def index(self) -> SearchIndex:
        if self._index is None:
            self._index = SearchIndex(self.graph, self.contexts)
        return self._index

    def label(self, ctx_id: str) -> str:
        c = self.ctx_by_id.get(ctx_id)
        return c["label"] if c else (ctx_id or "—")

    def brief(self, n: Node) -> dict:
        out = {
            "id": n.id,
            "kind": n.kind,
            "name": n.qualname or n.name,
            "file": n.file,
            "line": n.line,
            "context": n.context,
            "context_label": self.label(n.context),
        }
        if n.entrypoint:
            out["entrypoint"] = n.entrypoint.get("kind")
        return out

    def find(self, query: str) -> list[Node]:
        g = self.graph
        if query in g.nodes:
            return [g.nodes[query]]
        q = query.strip()
        hits = [n for n in g.nodes.values() if n.kind != "external" and n.qualname == q]
        if not hits and "." in q:
            parts = q.split(".")
            for i in range(len(parts) - 1, 0, -1):
                cand = ".".join(parts[:i]) + ":" + ".".join(parts[i:])
                if cand in g.nodes:
                    return [g.nodes[cand]]
        if not hits:
            hits = [n for n in g.nodes.values() if n.kind != "external" and n.name.lower() == q.lower()]
        if not hits:
            hits = [n for n in g.nodes.values() if n.kind == "module" and (n.id == q or n.file == q)]
        if not hits:
            hits = [n for n in g.nodes.values() if n.kind != "external" and n.id.endswith(q)]
        hits.sort(key=lambda n: (n.is_test, n.kind == "method", n.id))
        return hits

    def _ids_of(self, n: Node) -> set[str]:
        ids = {n.id}
        if n.kind in ("class", "module"):
            ids |= {c.id for c in self.graph.nodes.values() if c.parent == n.id}
        return ids

    # ---- queries -------------------------------------------------------
    def query(self, text: str, limit: int = 15, include_tests: bool = False) -> dict:
        results = []
        for doc_id, score in self.index.search(text, limit=limit, include_tests=include_tests):
            if doc_id.startswith("context:"):
                c = self.ctx_by_id[doc_id[8:]]
                results.append(
                    {
                        "id": c["id"],
                        "kind": "context",
                        "name": c["label"],
                        "score": score,
                        "files": list(c.get("modules", {}))[:5],
                    }
                )
            else:
                n = self.graph.nodes[doc_id]
                results.append({**self.brief(n), "score": score, "doc": n.doc})
        return {"query": text, "results": results}

    def where(self, n: Node) -> dict:
        info = self.brief(n)
        info.update(
            {
                "module": n.module,
                "end_line": n.end_line,
                "loc": n.loc,
                "complexity": n.complexity,
                "doc": n.doc,
                "decorators": n.decorators,
                "entrypoint": n.entrypoint,
                "fan_in": n.extra.get("fan_in", 0),
                "fan_out": n.extra.get("fan_out", 0),
                "tested_by": n.extra.get("tested_by", 0),
            }
        )
        if n.kind == "class":
            info["methods"] = sorted(c.name for c in self.graph.nodes.values() if c.parent == n.id)
        if n.kind == "module":
            info["composition"] = {self.label(k): v for k, v in n.extra.get("composition", {}).items()}
        move = next((m for m in self.plan.get("moves", []) if m["unit"] == n.id), None)
        if move:
            info["planned_move"] = {"to_module": move["to_module"], "to_file": move["to_file"]}
        return info

    def _edges(self, n: Node, direction: str) -> list[dict]:
        ids = self._ids_of(n)
        rows: dict[tuple[str, str], dict] = {}
        for i in ids:
            edges = self.graph.in_edges(i, USE_EDGES) if direction == "in" else self.graph.out_edges(i, USE_EDGES)
            for e in edges:
                other_id = e.source if direction == "in" else e.target
                if other_id in ids:
                    continue
                other = self.graph.nodes.get(other_id)
                if other is None:
                    continue
                key = (other_id, e.type)
                row = rows.setdefault(
                    key, {**self.brief(other), "relation": e.type, "count": 0, "lines": [], "confidence": e.confidence}
                )
                row["count"] += e.count
                row["lines"] = sorted(set(row["lines"] + e.lines))[:8]
        return sorted(rows.values(), key=lambda r: (r["kind"] == "module", r["relation"] == "tests", r["id"]))

    def callers(self, n: Node) -> dict:
        return {"symbol": self.brief(n), "callers": self._edges(n, "in")}

    def callees(self, n: Node) -> dict:
        return {"symbol": self.brief(n), "callees": self._edges(n, "out")}

    def impact(self, n: Node, depth: int = 4) -> dict:
        g = self.graph
        start = self._ids_of(n)
        seen: dict[str, int] = {i: 0 for i in start}
        queue = deque((i, 0) for i in start)
        while queue:
            cur, d = queue.popleft()
            if d >= depth:
                continue
            for e in g.in_edges(cur, USE_EDGES):
                src = g.nodes.get(e.source)
                if src is None:
                    continue
                targets = [src.id]
                if src.kind == "method" and src.parent in g.nodes:
                    targets.append(src.parent)
                for t in targets:
                    if t not in seen:
                        seen[t] = d + 1
                        queue.append((t, d + 1))
        affected = [g.nodes[i] for i in seen if i not in start and g.nodes[i].kind != "module"]
        by_ctx: dict[str, list[dict]] = defaultdict(list)
        for a in affected:
            if not a.is_test:
                by_ctx[a.context].append({**self.brief(a), "distance": seen[a.id]})
        entrypoints = [self.brief(a) | {"distance": seen[a.id]} for a in affected if a.entrypoint and not a.is_test]
        tests = sorted({a.file for a in affected if a.is_test})
        patch_refs = [r for r in g.string_refs if r["target"] in start]
        return {
            "symbol": self.brief(n),
            "depth": depth,
            "affected": sum(len(v) for v in by_ctx.values()),
            "by_context": {
                self.label(k): sorted(v, key=lambda r: (r["distance"], r["id"])) for k, v in sorted(by_ctx.items())
            },
            "entrypoints": sorted(entrypoints, key=lambda r: (r["distance"], r["id"])),
            "tests": tests,
            "patch_strings": [{"file": r["file"], "text": r["text"], "count": r.get("count", 1)} for r in patch_refs],
            "files": sorted({a.file for a in affected if not a.is_test}),
        }

    def path(self, a: Node, b: Node) -> dict:
        dg = nx.DiGraph()
        for e in self.graph.edges.values():
            if e.type in DEPENDENCY_EDGES or e.type in ("contains", "imports"):
                dg.add_edge(e.source, e.target, type=e.type)
        result = {"from": self.brief(a), "to": self.brief(b), "directed": True, "path": []}
        for directed in (True, False):
            graph = dg if directed else dg.to_undirected(as_view=True)
            try:
                ids = nx.shortest_path(graph, a.id, b.id)
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue
            steps = []
            for x, y in zip(ids, ids[1:], strict=False):
                data = dg.get_edge_data(x, y) or dg.get_edge_data(y, x) or {}
                steps.append({**self.brief(self.graph.nodes[y]), "via": data.get("type", "?")})
            result.update({"directed": directed, "path": [self.brief(a), *steps]})
            break
        return result

    def contexts_overview(self) -> dict:
        out = []
        for c in self.contexts.get("contexts", []):
            out.append(
                {
                    "id": c["id"],
                    "label": c["label"],
                    "domain": c.get("domain"),
                    "kind": c.get("kind"),
                    "loc": c.get("loc", 0),
                    "symbols": c.get("symbols", 0),
                    "files": len(c.get("modules", {})),
                    "entrypoints": len(c.get("entrypoints", [])),
                    "instability": c.get("instability"),
                    "cohesion": c.get("cohesion"),
                    "depends_on": c.get("efferent", []),
                }
            )
        return {
            "score": self.contexts.get("metrics", {}).get("score"),
            "contexts": out,
            "domains": self.contexts.get("domains", []),
        }

    def context_detail(self, ctx_id: str) -> dict | None:
        c = self.ctx_by_id.get(ctx_id) or next(
            (x for x in self.ctx_by_id.values() if x["label"].lower() == ctx_id.lower()), None
        )
        if c is None:
            matches = [
                x for x in self.ctx_by_id.values() if ctx_id.lower() in x["id"] or ctx_id.lower() in x["label"].lower()
            ]
            if len(matches) != 1:
                return None
            c = matches[0]
        members = [n for n in self.graph.symbols() if n.context == c["id"] and n.kind != "method"]
        boundary_in = Counter()
        boundary_out = Counter()
        for e in self.graph.edges.values():
            if e.type not in DEPENDENCY_EDGES:
                continue
            s, t = self.graph.nodes.get(e.source), self.graph.nodes.get(e.target)
            if not s or not t or s.is_test or t.is_test:
                continue
            if s.context == c["id"] and t.context and t.context != c["id"]:
                boundary_out[t.id] += 1
            elif t.context == c["id"] and s.context and s.context != c["id"]:
                boundary_in[t.id] += 1
        return {
            "id": c["id"],
            "label": c["label"],
            "domain": c.get("domain"),
            "loc": c.get("loc"),
            "modules": c.get("modules", {}),
            "entrypoints": [self.brief(self.graph.nodes[i]) for i in c.get("entrypoints", []) if i in self.graph.nodes],
            "members": [self.brief(n) for n in sorted(members, key=lambda n: (n.file, n.line))],
            "public_api": [
                self.brief(self.graph.nodes[i]) | {"uses_from_outside": k} for i, k in boundary_in.most_common(20)
            ],
            "depends_on": [self.brief(self.graph.nodes[i]) | {"uses": k} for i, k in boundary_out.most_common(20)],
            "tests": c.get("tests", []),
            "afferent": c.get("afferent", []),
            "efferent": c.get("efferent", []),
        }
