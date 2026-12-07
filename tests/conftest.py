from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from modumap.config import load_config
from modumap.pipeline import run


def write_tree(root: Path, files: dict[str, str]) -> Path:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content).lstrip("\n"), "utf-8")
    return root


MONOLITH = {
    "pyproject.toml": """
        [tool.pytest.ini_options]
        pythonpath = ["src"]

        [tool.modumap.plan]
        god_file_loc = 40
    """,
    "src/services/__init__.py": """
        from services.spark import SparkService
        from services.grafana import GrafanaService
        from services.billing import BillingService
    """,
    "src/services/spark.py": """
        class SparkService:
            \"\"\"Talks to the Spark gateway.\"\"\"

            def submit_job(self, sql: str) -> str:
                return self._post(sql)

            def job_status(self, job_id: str) -> str:
                return self._post(job_id)

            def _post(self, payload: str) -> str:
                return payload
    """,
    "src/services/grafana.py": """
        class GrafanaService:
            def list_dashboards(self) -> list:
                return []

            def dashboard_detail(self, uid: str) -> dict:
                return {"uid": uid}
    """,
    "src/services/billing.py": """
        class BillingService:
            def create_invoice(self, amount: int) -> int:
                return amount

            def refund_invoice(self, invoice_id: int) -> int:
                return invoice_id
    """,
    "src/main.py": """
        from fastmcp import FastMCP

        from services import BillingService, GrafanaService, SparkService

        mcp = FastMCP("demo")

        _SPARK_ACTIONS = ("submit", "status")


        # ---------------------------------------------------------------
        # Spark
        # ---------------------------------------------------------------


        @mcp.tool()
        def spark_submit(sql: str) -> str:
            if "submit" not in _SPARK_ACTIONS:
                return "no"
            service = SparkService()
            return service.submit_job(sql)


        @mcp.tool()
        def spark_status(job_id: str) -> str:
            service = SparkService()
            return service.job_status(job_id)


        # ---------------------------------------------------------------
        # Grafana
        # ---------------------------------------------------------------


        def _format_dashboard(item: dict) -> str:
            return str(item)


        @mcp.tool()
        def grafana_dashboards() -> str:
            service = GrafanaService()
            return ", ".join(_format_dashboard(d) for d in service.list_dashboards())


        @mcp.tool()
        def grafana_dashboard_detail(uid: str) -> str:
            service = GrafanaService()
            return _format_dashboard(service.dashboard_detail(uid))


        # ---------------------------------------------------------------
        # Billing
        # ---------------------------------------------------------------


        @mcp.tool()
        def billing_invoice(amount: int) -> int:
            service = BillingService()
            return service.create_invoice(amount)


        @mcp.tool()
        def billing_refund(invoice_id: int) -> int:
            service = BillingService()
            return service.refund_invoice(invoice_id)


        if __name__ == "__main__":
            mcp.run()
    """,
    "src/tests/test_spark.py": """
        from unittest.mock import patch

        import main


        def test_spark_submit():
            with patch("main.SparkService") as svc:
                svc.return_value.submit_job.return_value = "ok"
                assert main.spark_submit("select 1") == "ok"


        def test_billing():
            with patch("main.BillingService") as svc:
                svc.return_value.create_invoice.return_value = 1
                assert main.billing_invoice(1) == 1
    """,
}


@pytest.fixture
def monolith(tmp_path: Path) -> Path:
    return write_tree(tmp_path / "repo", MONOLITH)


@pytest.fixture
def analysed(monolith: Path):
    cfg = load_config(monolith)
    result = run(cfg)
    return cfg, result
