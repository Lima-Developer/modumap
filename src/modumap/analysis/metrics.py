"""File, symbol and context metrics plus the modularity health score.

Health score (0-100):
  40 * alignment     LOC-weighted average file cohesion (share of a file owned by its dominant context)
  20 * (1 - god)     share of LOC outside god files
  20 * (1 - cross)   share of dependency edges that stay inside a context
  10 * acyclic       1 - min(1, import_cycles / 5)
  10 * size          share of LOC in files with at most 600 lines
"""

from __future__ import annotations

import math
import shutil
import subprocess
from collections import Counter, defaultdict

import networkx as nx

from modumap.analysis.clustering import KERNEL_ID
from modumap.config import Config
from modumap.graph.model import DEPENDENCY_EDGES, Graph

LAYER_MODULE_NAMES = frozenset(
    {"config", "settings", "exceptions", "errors", "constants", "models", "schemas", "types", "enums", "utils",
     "helpers", "common", "conf", "consts", "dtos", "entities"}
)  # fmt: skip
SMALL_FILE_LOC = 600


def is_layer_module(module: str) -> bool:
    parts = module.split(".")
    return parts[-1] in LAYER_MODULE_NAMES or any(p in ("models", "schemas", "exceptions") for p in parts[:-1])


def _git_churn(cfg: Config) -> dict[str, dict]:
    git = shutil.which("git")
    if not cfg.use_git or not git or not (cfg.root / ".git").exists():
        return {}
    try:
        proc = subprocess.run(
            [git, "log", "--since=12.months", "--numstat", "--format=%x00", "--no-renames", "--", "*.py"],
            cwd=cfg.root,
            capture_output=True,
            timeout=30,
            check=True,
        )
    except (subprocess.SubprocessError, OSError):
        return {}
    churn: dict[str, dict] = defaultdict(lambda: {"commits": 0, "lines": 0})
    for commit in proc.stdout.decode("utf-8", "replace").split("\0"):
        for line in commit.strip().splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            added, deleted, path = parts
            rec = churn[path]
            rec["commits"] += 1
            rec["lines"] += (int(added) if added.isdigit() else 0) + (int(deleted) if deleted.isdigit() else 0)
    return dict(churn)


def import_cycles(graph: Graph) -> list[list[str]]:
    dg = nx.DiGraph()
    for e in graph.edges.values():
        if e.type != "imports":
            continue
        s, t = graph.nodes.get(e.source), graph.nodes.get(e.target)
        if s and t and s.kind == "module" and t.kind == "module" and not s.is_test and not t.is_test:
            dg.add_edge(e.source, e.target)
    cycles = [sorted(c) for c in nx.strongly_connected_components(dg) if len(c) > 1]
    return sorted(cycles, key=lambda c: (-len(c), c))


def compute_metrics(graph: Graph, contexts: dict, cfg: Config) -> None:
    churn = _git_churn(cfg)

    # symbol fan-in / fan-out (dependency edges, excluding tests)
    fan_in: Counter = Counter()
    fan_out: Counter = Counter()
    test_users: Counter = Counter()
    for e in graph.edges.values():
        if e.type in DEPENDENCY_EDGES:
            fan_out[e.source] += 1
            fan_in[e.target] += 1
        elif e.type == "tests":
            test_users[e.target] += 1
    for n in graph.symbols(include_tests=True):
        n.extra["fan_in"] = fan_in.get(n.id, 0)
        n.extra["fan_out"] = fan_out.get(n.id, 0)
        if test_users.get(n.id):
            n.extra["tested_by"] = test_users[n.id]

    # files
    files: list[dict] = []
    total_loc = 0
    for mod in sorted(graph.modules(include_tests=False), key=lambda m: m.id):
        comp: dict[str, int] = mod.extra.get("composition", {})
        unit_loc = sum(comp.values())
        cohesion = (max(comp.values()) / unit_loc) if unit_loc else 1.0
        n_ctx = sum(1 for v in comp.values() if unit_loc and v / unit_loc >= 0.05)
        members = [n for n in graph.symbols() if n.module == mod.id]
        complexity = sum(n.complexity for n in members if n.kind in ("function", "method"))
        layer = is_layer_module(mod.id)
        is_god = mod.loc >= cfg.god_file_loc and (
            (n_ctx >= 3 and cohesion < 0.6) or (mod.loc >= 2 * cfg.god_file_loc and n_ctx >= 2)
        )
        ch = churn.get(mod.file, {})
        rec = {
            "module": mod.id,
            "file": mod.file,
            "loc": mod.loc,
            "symbols": len([n for n in members if n.kind != "variable"]),
            "functions": len([n for n in members if n.kind in ("function", "method")]),
            "entrypoints": len([n for n in members if n.entrypoint]),
            "complexity": complexity,
            "context": mod.context,
            "composition": comp,
            "contexts": n_ctx,
            "cohesion": round(cohesion, 3),
            "is_god": bool(is_god and not layer),
            "is_layer": layer,
            "god_score": round((mod.loc / 1000) * (1 - cohesion) * max(n_ctx, 1), 3),
            "churn": ch,
        }
        mod.extra.update({k: rec[k] for k in ("cohesion", "contexts", "is_god", "is_layer", "complexity")})
        files.append(rec)
        total_loc += mod.loc

    # hotspots
    max_cx = max((f["complexity"] for f in files), default=1) or 1
    max_ch = max((f["churn"].get("lines", 0) for f in files), default=0)
    for f in files:
        cx = f["complexity"] / max_cx
        ch = math.log1p(f["churn"].get("lines", 0)) / math.log1p(max_ch) if max_ch else 0.0
        f["hotspot"] = round(cx * (0.5 + 0.5 * ch) if max_ch else cx, 3)

    cycles = import_cycles(graph)

    # dead code candidates
    exported = {(m.id, name) for m in graph.modules() for name in m.extra.get("exports", [])}
    dead: list[dict] = []
    for n in graph.symbols():
        if n.kind not in ("function", "class") or n.entrypoint or n.name.startswith("__"):
            continue
        if (n.module, n.name) in exported or fan_in.get(n.id, 0):
            continue
        dead.append(
            {"id": n.id, "file": n.file, "line": n.line, "loc": n.loc, "only_tests": bool(test_users.get(n.id))}
        )
    dead.sort(key=lambda d: (d["only_tests"], -d["loc"]))

    # context-level metrics
    ctx_list = contexts.get("contexts", [])
    ca: dict[str, set] = defaultdict(set)
    ce: dict[str, set] = defaultdict(set)
    internal: Counter = Counter()
    external: Counter = Counter()
    cross_edges = all_edges = 0
    for e in graph.edges.values():
        if e.type not in DEPENDENCY_EDGES:
            continue
        s, t = graph.nodes.get(e.source), graph.nodes.get(e.target)
        if not s or not t or s.is_test or t.is_test or not s.context or not t.context or s.kind == "module":
            continue
        all_edges += 1
        if s.context == t.context:
            internal[s.context] += 1
        else:
            cross_edges += 1
            external[s.context] += 1
            ce[s.context].add(t.context)
            ca[t.context].add(s.context)
    for c in ctx_list:
        cid = c["id"]
        efferent, afferent = len(ce[cid]), len(ca[cid])
        c["afferent"] = sorted(ca[cid])
        c["efferent"] = sorted(ce[cid])
        c["instability"] = round(efferent / (efferent + afferent), 3) if efferent + afferent else 0.0
        tot = internal[cid] + external[cid]
        c["cohesion"] = round(internal[cid] / tot, 3) if tot else 1.0
        c["files"] = len(c.get("modules", {}))

    # health score
    scored = [f for f in files if f["composition"]]
    scored_loc = sum(f["loc"] for f in scored) or 1
    alignment = sum(f["cohesion"] * f["loc"] for f in scored) / scored_loc
    god_loc = sum(f["loc"] for f in files if f["is_god"])
    god_share = god_loc / (total_loc or 1)
    cross = cross_edges / all_edges if all_edges else 0.0
    acyclic = 1 - min(1.0, len(cycles) / 5)
    size = sum(f["loc"] for f in files if f["loc"] <= SMALL_FILE_LOC) / (total_loc or 1)
    parts = {
        "alignment": round(40 * alignment, 1),
        "god_files": round(20 * (1 - god_share), 1),
        "coupling": round(20 * (1 - cross), 1),
        "cycles": round(10 * acyclic, 1),
        "file_size": round(10 * size, 1),
    }
    score = round(sum(parts.values()))

    contexts["files"] = sorted(files, key=lambda f: (-f["god_score"], f["module"]))
    contexts["metrics"] = {
        "score": score,
        "score_parts": parts,
        "alignment": round(alignment, 3),
        "god_share": round(god_share, 3),
        "cross_ratio": round(cross, 3),
        "cycles": cycles,
        "dead_code": dead[:200],
        "totals": {
            "files": len(graph.modules(include_tests=False)),
            "test_files": len([m for m in graph.modules() if m.is_test]),
            "loc": total_loc,
            "symbols": len([n for n in graph.symbols() if n.kind != "variable"]),
            "functions": len([n for n in graph.symbols() if n.kind in ("function", "method")]),
            "classes": len([n for n in graph.symbols() if n.kind == "class"]),
            "entrypoints": len([n for n in graph.symbols() if n.entrypoint]),
            "contexts": len([c for c in ctx_list if c.get("kind") != "kernel"]),
            "has_kernel": any(c["id"] == KERNEL_ID for c in ctx_list),
            "god_files": len([f for f in files if f["is_god"]]),
            "edges": len([e for e in graph.edges.values() if e.type != "contains"]),
            "externals": len([n for n in graph.nodes.values() if n.kind == "external" and not n.stdlib]),
            "ambiguous_edges": len([e for e in graph.edges.values() if e.confidence == "ambiguous"]),
        },
        "churn_available": bool(churn),
    }
