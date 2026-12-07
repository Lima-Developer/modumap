"""End-to-end analysis pipeline with an incremental extraction cache."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from modumap import SCHEMA_VERSION, __version__
from modumap.config import Config
from modumap.extract.facts import FileFacts
from modumap.extract.visitor import extract
from modumap.graph.builder import build_graph
from modumap.graph.model import Graph
from modumap.scanner import SourceFile, scan

CACHE_FILE = "cache.json"
Progress = Callable[[str], None]


@dataclass
class AnalysisResult:
    graph: Graph
    contexts: dict
    plan: dict
    timings: dict[str, float] = field(default_factory=dict)
    files: int = 0
    cached: int = 0
    parse_errors: list[str] = field(default_factory=list)


def _load_cache(path: Path) -> dict:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if data.get("version") != __version__:
        return {}
    return data.get("files", {})


def extract_all(cfg: Config, files: list[SourceFile], cache: dict) -> tuple[list[tuple[SourceFile, FileFacts]], int]:
    results: list[tuple[SourceFile, FileFacts]] = []
    hits = 0
    for sf in files:
        try:
            data = sf.path.read_bytes()
        except OSError:
            continue
        sha = hashlib.sha256(data).hexdigest()
        cached = cache.get(sf.rel)
        if cached and cached.get("sha") == sha and cached.get("module") == sf.module:
            facts = FileFacts.from_dict(cached)
            hits += 1
        else:
            facts = extract(sf.module, sf.rel, data, sf.is_package)
        results.append((sf, facts))
    return results, hits


def run(cfg: Config, progress: Progress | None = None, write: bool = True) -> AnalysisResult:
    from modumap.analysis.clustering import detect_contexts
    from modumap.analysis.metrics import compute_metrics
    from modumap.suggest.planner import build_plan

    step = progress or (lambda _msg: None)
    timings: dict[str, float] = {}

    t0 = time.perf_counter()
    step("scan")
    files = scan(cfg)
    timings["scan"] = time.perf_counter() - t0

    t = time.perf_counter()
    step("extract")
    cache_path = cfg.out_dir / CACHE_FILE
    cache = _load_cache(cache_path)
    extracted, hits = extract_all(cfg, files, cache)
    timings["extract"] = time.perf_counter() - t

    t = time.perf_counter()
    step("resolve")
    graph = build_graph(extracted)
    graph.meta.update(
        {
            "schema_version": SCHEMA_VERSION,
            "tool_version": __version__,
            "root": cfg.root.name,
            "source_roots": [r.relative_to(cfg.root).as_posix() or "." for r in cfg.source_roots],
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
    )
    timings["resolve"] = time.perf_counter() - t

    t = time.perf_counter()
    step("cluster")
    contexts = detect_contexts(graph, cfg)
    timings["cluster"] = time.perf_counter() - t

    t = time.perf_counter()
    step("metrics")
    compute_metrics(graph, contexts, cfg)
    timings["metrics"] = time.perf_counter() - t

    t = time.perf_counter()
    step("plan")
    plan = build_plan(graph, contexts, cfg)
    timings["plan"] = time.perf_counter() - t

    result = AnalysisResult(
        graph=graph,
        contexts=contexts,
        plan=plan,
        timings=timings,
        files=len(files),
        cached=hits,
        parse_errors=[f.rel for _, f in extracted if f.error],
    )
    if write:
        step("write")
        t = time.perf_counter()
        from modumap.report import write_artifacts

        write_artifacts(cfg, result)
        cfg.out_dir.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps({"version": __version__, "files": {f.rel: f.to_dict() for _, f in extracted}}),
            "utf-8",
        )
        timings["write"] = time.perf_counter() - t
    timings["total"] = time.perf_counter() - t0
    return result
