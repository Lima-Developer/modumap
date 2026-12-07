def moves(result):
    return {m["unit"]: m["to_module"] for m in result.plan["moves"]}


def test_plan_splits_god_file_by_context_and_layer(analysed):
    _, result = analysed
    plan = result.plan
    assert plan["origins"] == ["main"]
    assert plan["strategy"] == "layered"  # services/ package exists
    mv = moves(result)
    assert mv["main:spark_submit"].startswith("tools.")
    assert mv["main:spark_submit"] == mv["main:spark_status"]
    assert mv["main:grafana_dashboards"] == mv["main:_format_dashboard"]  # helpers follow their users
    assert mv["main:spark_submit"] != mv["main:grafana_dashboards"]
    assert "main:_SPARK_ACTIONS" in mv and mv["main:_SPARK_ACTIONS"] == mv["main:spark_submit"]


def test_shared_state_goes_to_kernel_module_and_no_cycles(analysed):
    _, result = analysed
    plan = result.plan
    assert plan["kernel_module"] == "server"
    assert moves(result)["main:mcp"] == "server"
    assert plan["predicted_cycles"] == []
    kernel_step = next(s for s in plan["steps"] if s["kind"] == "kernel")
    assert "from fastmcp import FastMCP" in kernel_step["modules"][0]["header"]


def test_new_module_header_and_registration(analysed):
    _, result = analysed
    step = next(
        s
        for s in result.plan["steps"]
        if s["kind"] == "move" and any(u["id"] == "main:spark_submit" for m in s["modules"] for u in m["units"])
    )
    header = step["modules"][0]["header"]
    assert "from server import mcp" in header
    assert "SparkService" in header
    adds = step["origin_changes"][0]["add"]
    assert any(a.startswith("import tools.") and "noqa: F401" in a for a in adds)


def test_patch_targets_follow_the_test_that_uses_them(analysed):
    _, result = analysed
    patches = [p for s in result.plan["steps"] for p in s.get("patch_updates", [])]
    spark = next(p for p in patches if p["before"] == "main.SparkService")
    target = moves(result)["main:spark_submit"]
    assert spark["after"] == [f"{target}.SparkService"]
    assert spark["precise"]
    billing = next(p for p in patches if p["before"] == "main.BillingService")
    assert billing["after"] == [f"{moves(result)['main:billing_invoice']}.BillingService"]


def test_attribute_updates_for_tests_using_module_import(analysed):
    _, result = analysed
    attrs = [a for s in result.plan["steps"] for a in s.get("attr_updates", [])]
    assert any(a["before"] == "main.spark_submit" and a["after"].endswith(".spark_submit") for a in attrs)


def test_plan_predicts_better_score(analysed):
    _, result = analysed
    assert result.plan["after"]["score"] > result.contexts["metrics"]["score"]


def test_no_plan_for_clean_repo(tmp_path):
    from conftest import write_tree

    from modumap.config import load_config
    from modumap.pipeline import run

    root = write_tree(
        tmp_path, {"a.py": "def f():\n    return 1\n", "b.py": "from a import f\n\ndef g():\n    return f()\n"}
    )
    result = run(load_config(root), write=False)
    assert result.plan["steps"] == []
