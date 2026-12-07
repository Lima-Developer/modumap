from modumap.extract.plugins import detect_entrypoint
from modumap.extract.visitor import extract

SOURCE = b'''
"""Module doc."""
import logging
from pkg.sub import Thing as Alias

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------
# Section title
# ---------------------------------------------------------------


class Repo:
    client: Alias

    def __init__(self, svc: "Service"):
        self.svc = svc
        self.other = Alias()

    def load(self, key):
        if key and self.svc:
            return self.other.fetch(key)
        return [x for x in self.svc.items() if x]


@app.tool()
async def handler(value: int) -> "Repo":
    """Handle things."""
    from pkg.lazy import helper
    local = Repo(value)
    helper()
    return local.load(value)


TARGET = "pkg.sub.Thing"
'''


def facts():
    return extract("mod", "mod.py", SOURCE)


def test_symbols_and_kinds():
    f = facts()
    by_name = {s.qualname: s for s in f.symbols}
    assert {"Repo", "Repo.__init__", "Repo.load", "handler", "logger", "TARGET"} <= set(by_name)
    assert by_name["Repo.load"].kind == "method"
    assert by_name["handler"].is_async
    assert by_name["handler"].doc == "Handle things."
    assert by_name["logger"].replicable
    assert f.doc == "Module doc."


def test_imports_including_function_scope():
    f = facts()
    scopes = {(i.alias, i.scope) for i in f.imports}
    assert ("logging", "") in scopes
    assert ("Alias", "") in scopes
    assert ("helper", "handler") in scopes


def test_types_attr_types_and_calls():
    f = facts()
    by_name = {s.qualname: s for s in f.symbols}
    repo = by_name["Repo"]
    assert repo.attr_types["svc"] == "T:Service"
    assert repo.attr_types["other"] == "C:Alias"
    assert repo.attr_types["client"] == "T:Alias"
    handler = by_name["handler"]
    assert handler.local_types["local"] == "C:Repo"
    calls = {u.expr for u in handler.usages if u.kind == "call"}
    assert {"Repo", "helper", "local.load"} <= calls
    assert handler.returns == "Repo"
    assert handler.decorators == ["app.tool"]


def test_locals_are_not_reported_as_usages():
    f = facts()
    load = next(s for s in f.symbols if s.qualname == "Repo.load")
    assert not any(u.expr == "x" for u in load.usages)
    assert not any(u.expr == "key" for u in load.usages)


def test_complexity_sections_and_strings():
    f = facts()
    load = next(s for s in f.symbols if s.qualname == "Repo.load")
    assert load.complexity >= 4  # if + boolop + comprehension(+if)
    assert any(title == "Section title" for _, title in f.sections)
    assert ("pkg.sub.Thing", 37) in [(t, n) for t, n in f.string_refs] or any(
        t == "pkg.sub.Thing" for t, _ in f.string_refs
    )


def test_syntax_error_is_reported_not_raised():
    f = extract("bad", "bad.py", b"def broken(:\n")
    assert f.error.startswith("SyntaxError")
    assert f.symbols == []


def test_fastmcp_entrypoint_detection():
    f = extract(
        "m",
        "m.py",
        b"from fastmcp import FastMCP\nmcp = FastMCP('x')\n@mcp.resource('data://a/{b}')\ndef res(b): ...\n",
    )
    sym = next(s for s in f.symbols if s.name == "res")
    ep = detect_entrypoint(sym, {"fastmcp"}, False, False)
    assert ep == {
        "framework": "fastmcp",
        "kind": "resource",
        "arg": "data://a/{b}",
        "registry": "mcp",
        "on_import": True,
    }
