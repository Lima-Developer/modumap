"""Framework plugins that recognise entrypoints (tools, routes, commands, tests).

Entrypoints are never reported as dead code and anchor the planner's interface layer.
"""

from __future__ import annotations

from collections.abc import Callable

from modumap.extract.facts import SymbolFacts

EntrypointDetector = Callable[[SymbolFacts, str, str, set[str], bool], dict | None]

_HTTP_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "api_route", "websocket", "route"}


def _fastmcp(sym: SymbolFacts, dec: str, arg: str, ext: set[str], is_test: bool) -> dict | None:
    if not ({"fastmcp", "mcp"} & ext):
        return None
    head, _, attr = dec.rpartition(".")
    kinds = {"tool": "tool", "resource": "resource", "prompt": "prompt", "custom_route": "route"}
    if head and attr in kinds:
        return {"framework": "fastmcp", "kind": kinds[attr], "arg": arg, "registry": head, "on_import": True}
    return None


def _web(sym: SymbolFacts, dec: str, arg: str, ext: set[str], is_test: bool) -> dict | None:
    framework = next((f for f in ("fastapi", "flask", "starlette", "litestar") if f in ext), None)
    if not framework:
        return None
    head, _, attr = dec.rpartition(".")
    if head and attr in _HTTP_VERBS:
        return {"framework": framework, "kind": "route", "arg": arg, "registry": head, "on_import": True}
    return None


def _cli(sym: SymbolFacts, dec: str, arg: str, ext: set[str], is_test: bool) -> dict | None:
    framework = next((f for f in ("click", "typer") if f in ext), None)
    if not framework:
        return None
    head, _, attr = dec.rpartition(".")
    if attr in ("command", "group", "callback"):
        return {"framework": framework, "kind": "command", "arg": arg, "registry": head, "on_import": True}
    return None


def _tasks(sym: SymbolFacts, dec: str, arg: str, ext: set[str], is_test: bool) -> dict | None:
    if "celery" not in ext and "dramatiq" not in ext:
        return None
    head, _, attr = dec.rpartition(".")
    if attr in ("task", "shared_task", "actor") or dec in ("shared_task", "actor"):
        return {"framework": "celery", "kind": "task", "arg": arg, "registry": head, "on_import": True}
    return None


def _pytest(sym: SymbolFacts, dec: str, arg: str, ext: set[str], is_test: bool) -> dict | None:
    if dec.endswith("fixture"):
        return {"framework": "pytest", "kind": "fixture", "arg": "", "registry": "", "on_import": False}
    return None


DETECTORS: list[EntrypointDetector] = [_fastmcp, _web, _cli, _tasks, _pytest]


def detect_entrypoint(sym: SymbolFacts, ext: set[str], is_test: bool, has_main_guard: bool) -> dict | None:
    for dec, arg in zip(sym.decorators, sym.decorator_args or [""] * len(sym.decorators), strict=False):
        for detector in DETECTORS:
            found = detector(sym, dec, arg, ext, is_test)
            if found:
                return found
    if is_test and sym.kind in ("function", "method") and sym.name.startswith("test"):
        return {"framework": "pytest", "kind": "test", "arg": "", "registry": "", "on_import": False}
    if sym.kind == "function" and sym.name == "main" and has_main_guard:
        return {"framework": "python", "kind": "main", "arg": "", "registry": "", "on_import": False}
    return None
