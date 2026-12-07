from pathlib import Path

from conftest import write_tree

from modumap.config import load_config
from modumap.graph.builder import build_graph
from modumap.pipeline import extract_all
from modumap.scanner import scan


def build(root: Path):
    cfg = load_config(root)
    files = scan(cfg)
    extracted, _ = extract_all(cfg, files, {})
    return build_graph(extracted), files


def edge_types(g, source, target):
    return {e.type for e in g.edges.values() if e.source == source and e.target == target}


def test_src_root_aliases_and_reexports(monolith):
    g, files = build(monolith)
    modules = {f.module for f in files}
    assert {"main", "services", "services.spark"} <= modules
    # "from services import SparkService" resolves through services/__init__.py to the real class
    assert "calls" in edge_types(g, "main:spark_submit", "services.spark:SparkService")
    # constructor assignment gives the local variable a type -> method call is inferred
    calls = [e for e in g.edges.values() if e.source == "main:spark_submit" and e.target.endswith("submit_job")]
    assert calls and calls[0].confidence == "inferred"
    # module-level import edge targets the package that executes
    assert "imports" in edge_types(g, "main", "services")


def test_self_calls_and_globals(monolith):
    g, _ = build(monolith)
    assert "calls" in edge_types(g, "services.spark:SparkService.submit_job", "services.spark:SparkService._post")
    assert "reads_global" in edge_types(g, "main:spark_submit", "main:_SPARK_ACTIONS")
    assert "decorated_by" in edge_types(g, "main:spark_submit", "main:mcp")


def test_entrypoints_tests_and_patch_strings(monolith):
    g, _ = build(monolith)
    tools = [n for n in g.nodes.values() if n.entrypoint and n.entrypoint["kind"] == "tool"]
    assert len(tools) == 6
    assert "tests" in edge_types(g, "tests.test_spark:test_spark_submit", "main:spark_submit")
    refs = {r["text"]: r for r in g.string_refs}
    assert refs["main.SparkService"]["target_module"] == "main"
    assert refs["main.SparkService"]["defined"] is False


def test_relative_imports_and_inheritance(tmp_path):
    root = write_tree(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/base.py": "class Base:\n    def run(self):\n        return 1\n",
            "pkg/child.py": (
                "from .base import Base\n\nclass Child(Base):\n    def go(self):\n        return self.run()\n"
            ),
        },
    )
    g, _ = build(root)
    assert "inherits" in edge_types(g, "pkg.child:Child", "pkg.base:Base")
    assert "calls" in edge_types(g, "pkg.child:Child.go", "pkg.base:Base.run")


def test_secrets_files_are_never_scanned(tmp_path):
    root = write_tree(tmp_path, {"app.py": "x = 1\n", ".env-production": "TOKEN=secret\n", ".venv/lib/x.py": "y = 2\n"})
    _, files = build(root)
    assert [f.rel for f in files] == ["app.py"]
