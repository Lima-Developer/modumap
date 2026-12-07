import json
import threading
import urllib.error
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer

import pytest

from modumap import cli
from modumap.agent.queries import Workspace
from modumap.server import Handler


def run_cli(capsys, *args):
    code = cli.main(list(args))
    return code, capsys.readouterr().out


def test_queries_on_workspace(analysed):
    cfg, _ = analysed
    ws = Workspace(cfg.out_dir)
    node = ws.find("SparkService")[0]
    callers = {r["id"] for r in ws.callers(node)["callers"]}
    assert {"main:spark_submit", "main:spark_status"} <= callers
    impact = ws.impact(node)
    assert any(e["id"] == "main:spark_submit" for e in impact["entrypoints"])
    assert "src/tests/test_spark.py" in impact["tests"]
    assert ws.query("spark submit")["results"][0]["id"] == "main:spark_submit"
    path = ws.path(ws.find("spark_submit")[0], ws.find("SparkService._post")[0])
    assert path["path"][-1]["id"] == "services.spark:SparkService._post"


def test_cli_json_outputs(analysed, capsys):
    cfg, _ = analysed
    base = ["-C", str(cfg.root), "--json"]
    code, out = run_cli(capsys, "where", "spark_submit", *base)
    assert code == 0 and json.loads(out)["entrypoint"]["kind"] == "tool"
    code, out = run_cli(capsys, "plan", "2", *base)
    assert json.loads(out)["kind"] == "kernel"
    code, out = run_cli(capsys, "context", *base)
    assert json.loads(out)["contexts"]
    with pytest.raises(SystemExit) as exc:
        cli.main(["where", "does_not_exist", *base])
    assert exc.value.code == 2


def test_cli_analyze_human_output(monolith, capsys):
    code, out = run_cli(capsys, "analyze", str(monolith))
    assert code == 0
    assert "modumap" in out and "Contextos" in out


@pytest.fixture
def server(tmp_path):
    web = tmp_path / "web"
    data = tmp_path / "data"
    web.mkdir()
    data.mkdir()
    (web / "index.html").write_text("<html>ui</html>")
    (data / "graph.json").write_text("{}")
    (tmp_path / "secret.txt").write_text("nope")
    (data / "cache.json").write_text("{}")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, data_dir=data, web_dir=web.resolve()))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def fetch(url):
    try:
        with urllib.request.urlopen(url) as res:
            return res.status, res.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, ""


def test_server_serves_only_whitelisted_data(server):
    assert fetch(server + "/data/graph.json") == (200, "{}")
    assert fetch(server + "/data/cache.json")[0] == 404
    assert fetch(server + "/data/../secret.txt")[0] in (404, 200)
    status, body = fetch(server + "/%2e%2e/secret.txt")
    assert "nope" not in body
    req = urllib.request.Request(server + "/", method="POST")
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)
    assert exc.value.code == 405


def test_agents_write_is_idempotent_and_preserves_content(monolith, capsys):
    agents = monolith / "AGENTS.md"
    agents.write_text("# Regras do time\n\nUse ruff.\n", "utf-8")
    assert cli.main(["agents", "--write", "-C", str(monolith)]) == 0
    first = agents.read_text()
    assert first.startswith("# Regras do time") and "Use ruff." in first
    assert first.count("<!-- modumap:start -->") == 1 and ".modumap/REPORT.md" in first
    capsys.readouterr()
    assert cli.main(["agents", "--write", "-C", str(monolith), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "unchanged"
    assert agents.read_text() == first
    assert cli.main(["agents", "--remove", "-C", str(monolith)]) == 0
    assert agents.read_text() == "# Regras do time\n\nUse ruff.\n"


def test_agents_write_creates_file_and_remove_deletes_it(monolith):
    agents = monolith / "AGENTS.md"
    assert cli.main(["agents", "--write", "-C", str(monolith)]) == 0
    assert agents.is_file()
    assert cli.main(["agents", "--remove", "-C", str(monolith)]) == 0
    assert not agents.exists()
