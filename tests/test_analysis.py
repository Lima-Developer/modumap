import json

from modumap.analysis.clustering import KERNEL_ID
from modumap.config import load_config
from modumap.pipeline import run


def contexts_by_unit(result):
    return {u: c["id"] for c in result.contexts["contexts"] for u in c["units"]}


def test_contexts_separate_domains(analysed):
    _, result = analysed
    owner = contexts_by_unit(result)
    assert owner["main:spark_submit"] == owner["main:spark_status"] == owner["services.spark:SparkService"]
    assert owner["main:grafana_dashboards"] == owner["main:_format_dashboard"]
    assert owner["main:spark_submit"] != owner["main:grafana_dashboards"] != owner["main:billing_invoice"]
    assert owner["main:mcp"] == KERNEL_ID


def test_clustering_is_deterministic(monolith):
    first = run(load_config(monolith), write=False)
    second = run(load_config(monolith), write=False)
    assert contexts_by_unit(first) == contexts_by_unit(second)
    assert [c["id"] for c in first.contexts["contexts"]] == [c["id"] for c in second.contexts["contexts"]]


def test_god_file_and_score(analysed):
    _, result = analysed
    files = {f["module"]: f for f in result.contexts["files"]}
    assert files["main"]["is_god"]
    assert files["main"]["contexts"] >= 3
    metrics = result.contexts["metrics"]
    assert 0 <= metrics["score"] <= 100
    assert metrics["cycles"] == []


def test_pins_and_renames(monolith):
    (monolith / "modumap.toml").write_text(
        '[contexts.pin]\n"Faturamento" = ["main:billing_*", "services.billing:*"]\n', "utf-8"
    )
    result = run(load_config(monolith), write=False)
    owner = contexts_by_unit(result)
    assert owner["main:billing_invoice"] == owner["services.billing:BillingService"] == "faturamento"


def test_artifacts_written(analysed):
    cfg, _ = analysed
    for name in ("graph.json", "contexts.json", "plan.json", "REPORT.md", "MODULARIZATION_PLAN.md", "AGENTS.md"):
        assert (cfg.out_dir / name).is_file(), name
    graph = json.loads((cfg.out_dir / "graph.json").read_text())
    assert graph["meta"]["schema_version"] == 1


def test_incremental_cache(monolith):
    cfg = load_config(monolith)
    run(cfg)
    again = run(cfg)
    assert again.cached == again.files
