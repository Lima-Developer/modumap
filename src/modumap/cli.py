"""Command-line interface. Human-friendly output with ``rich``; ``--json`` for agents."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from rich import box
from rich.columns import Columns
from rich.console import Console, Group
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from modumap import __version__
from modumap.palette import AMBER, CORAL, GREEN, MUTED, PRIMARY, VIOLET, context_color

console = Console(highlight=False)
err = Console(stderr=True, highlight=False)

STEP_LABELS = {
    "scan": "Escaneando arquivos",
    "extract": "Lendo AST",
    "resolve": "Resolvendo relações",
    "cluster": "Detectando contextos",
    "metrics": "Calculando métricas",
    "plan": "Montando plano de modularização",
    "write": "Gravando artefatos",
}


# ---------------------------------------------------------------------------
# visual helpers
# ---------------------------------------------------------------------------
def _gradient(text: str, start: str = PRIMARY, end: str = VIOLET) -> Text:
    def rgb(h: str) -> tuple[int, int, int]:
        return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)

    a, b = rgb(start), rgb(end)
    out = Text()
    n = max(len(text) - 1, 1)
    for i, ch in enumerate(text):
        t = i / n
        c = tuple(round(a[k] + (b[k] - a[k]) * t) for k in range(3))
        out.append(ch, style=f"bold #{c[0]:02x}{c[1]:02x}{c[2]:02x}")
    return out


def banner(subtitle: str = "mapa de contextos para monólitos Python") -> None:
    line = Text("  ◆ ", style=f"bold {PRIMARY}") + _gradient("modumap") + Text(f"  v{__version__}", style=MUTED)
    console.print()
    console.print(line)
    console.print(Text(f"    {subtitle}", style=MUTED))
    console.print()


def score_color(score: float) -> str:
    return GREEN if score >= 80 else AMBER if score >= 60 else CORAL


def bar(fraction: float, width: int = 18, color: str = PRIMARY) -> Text:
    fraction = max(0.0, min(1.0, fraction))
    full = round(fraction * width)
    return Text("━" * full, style=color) + Text("━" * (width - full), style="#3A3D4F")


def stacked(composition: dict[str, int], colors: dict[str, str], width: int = 28) -> Text:
    total = sum(composition.values()) or 1
    out = Text()
    used = 0
    items = list(composition.items())
    for i, (ctx, v) in enumerate(items):
        n = round(v / total * width) if i < len(items) - 1 else width - used
        n = max(n, 0)
        used += n
        out.append("█" * n, style=colors.get(ctx, MUTED))
    return out


def _ctx_maps(contexts: dict) -> tuple[dict[str, str], dict[str, str]]:
    domains = {d["id"]: d for d in contexts.get("domains", [])}
    colors, labels = {}, {}
    for c in contexts.get("contexts", []):
        colors[c["id"]] = context_color(c.get("color", 0), c.get("kind", ""))
        dom = domains.get(c.get("domain", ""))
        labels[c["id"]] = f"{dom['label']} › {c['label']}" if dom and len(dom["contexts"]) > 1 else c["label"]
    return colors, labels


def kpi(label: str, value: str, color: str = "white") -> Panel:
    body = Group(Text(value, style=f"bold {color}"), Text(label, style=MUTED))
    return Panel(body, box=box.ROUNDED, border_style="#3A3D4F", padding=(0, 2), width=18)


def dump(data: object) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


# ---------------------------------------------------------------------------
# workspace resolution
# ---------------------------------------------------------------------------
def _paths(args: argparse.Namespace) -> tuple[Path, Path]:
    repo = Path(getattr(args, "path", None) or args.repo or ".").resolve()
    out = Path(args.out).resolve() if args.out else repo / ".modumap"
    return repo, out


def _workspace(args: argparse.Namespace):
    from modumap.agent.queries import ArtifactsMissing, Workspace

    repo, out = _paths(args)
    try:
        return Workspace(out)
    except ArtifactsMissing:
        if not repo.is_dir():
            err.print(Text(f"Diretório não encontrado: {repo}", style=CORAL))
            raise SystemExit(1) from None
        err.print(Text(f"Sem artefatos em {out}. Rodando a análise primeiro…", style=MUTED))
        from modumap.config import load_config
        from modumap.pipeline import run

        run(load_config(repo, out))
        return Workspace(out)


def _resolve_symbol(ws, query: str, as_json: bool):
    hits = ws.find(query)
    if len(hits) == 1:
        return hits[0]
    if not hits:
        suggestions = ws.query(query, limit=8)["results"]
        if as_json:
            dump({"error": "not_found", "query": query, "suggestions": suggestions})
        else:
            console.print(Text(f"Nenhum símbolo chamado '{query}'.", style=CORAL))
            if suggestions:
                console.print(Text("Talvez você quis dizer:", style=MUTED))
                for s in suggestions:
                    console.print(f"  • [bold]{s['id']}[/]  [dim]{s.get('file', '')}[/]")
        raise SystemExit(2)
    if as_json:
        dump({"error": "ambiguous", "query": query, "candidates": [ws.brief(h) for h in hits[:30]]})
    else:
        console.print(Text(f"'{query}' é ambíguo. Use o id completo:", style=AMBER))
        for h in hits[:30]:
            console.print(f"  • [bold]{h.id}[/]  [dim]{h.file}:{h.line} · {h.kind}[/]")
    raise SystemExit(2)


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------
def cmd_analyze(args: argparse.Namespace) -> int:
    from modumap.config import load_config
    from modumap.pipeline import run

    repo, out = _paths(args)
    if not repo.is_dir():
        err.print(Text(f"Diretório não encontrado: {repo}", style=CORAL))
        return 1
    cfg = load_config(repo, out)
    quiet = args.json or args.quiet
    if not quiet:
        banner()
        console.print(Text(f"  repositório  {repo}", style=MUTED))
        console.print(Text(f"  saída        {out}", style=MUTED))
        console.print()

    state = {"step": None, "t": time.perf_counter()}

    def progress(step: str) -> None:
        now = time.perf_counter()
        if state["step"] and not quiet:
            label = STEP_LABELS.get(state["step"], state["step"])
            console.print(
                Text("  ✓ ", style=GREEN)
                + Text(f"{label:<34}")
                + Text(f"{(now - state['t']) * 1000:>6.0f} ms", style=MUTED)
            )
        state.update(step=step, t=now)
        if status is not None and step in STEP_LABELS:
            status.update(Text(f" {STEP_LABELS.get(step, step)}…", style=PRIMARY))

    status = None if quiet or not console.is_terminal else console.status("", spinner="dots", spinner_style=PRIMARY)
    if status:
        status.start()
    try:
        result = run(cfg, progress=progress)
        progress("done")
    finally:
        if status:
            status.stop()

    if args.json:
        m = result.contexts["metrics"]
        dump(
            {
                "out_dir": str(out),
                "score": m["score"],
                "totals": m["totals"],
                "plan": result.plan.get("summary"),
                "timings": result.timings,
            }
        )
        return 0
    if args.quiet:
        console.print(f"modumap: nota {result.contexts['metrics']['score']}/100 · artefatos em {out}")
        return 0
    _print_summary(result, out)
    return 0


def _print_summary(result, out: Path) -> None:
    ctx = result.contexts
    m = ctx["metrics"]
    t = m["totals"]
    colors, labels = _ctx_maps(ctx)
    score = m["score"]
    sc = score_color(score)
    after = (result.plan.get("after") or {}).get("score")

    score_body = Group(
        Text.assemble((f"{score}", f"bold {sc}"), (" /100", MUTED)),
        bar(score / 100, 26, sc),
        Text("nota de modularidade", style=MUTED),
        *([Text.assemble(("após o plano → ", MUTED), (f"{after}", f"bold {score_color(after)}"))] if after else []),
    )
    console.print()
    console.print(
        Panel(
            score_body,
            box=box.ROUNDED,
            border_style=sc,
            padding=(1, 3),
            title="[bold]Saúde[/]",
            title_align="left",
            width=40,
        )
    )
    console.print(
        Columns(
            [
                kpi("arquivos", str(t["files"])),
                kpi("linhas", f"{t['loc']:,}".replace(",", ".")),
                kpi("funções", str(t["functions"])),
                kpi("entrypoints", str(t["entrypoints"]), PRIMARY),
                kpi("contextos", str(t["contexts"]), VIOLET),
                kpi("god files", str(t["god_files"]), CORAL if t["god_files"] else GREEN),
                kpi("ciclos", str(len(m["cycles"])), CORAL if m["cycles"] else GREEN),
            ],
            padding=(0, 1),
        )
    )

    table = Table(
        box=box.SIMPLE_HEAD,
        header_style=f"bold {MUTED}",
        title="Contextos",
        title_style="bold",
        title_justify="left",
        pad_edge=False,
    )
    table.add_column("", width=2)
    table.add_column("Contexto", min_width=28)
    table.add_column("LOC", justify="right")
    table.add_column("Arquivos", justify="right")
    table.add_column("Entry", justify="right")
    table.add_column("Coesão")
    table.add_column("Arquivo principal", style=MUTED)
    for c in ctx["contexts"]:
        cohesion = c.get("cohesion", 1.0)
        table.add_row(
            Text("●", style=colors[c["id"]]),
            Text(labels[c["id"]], style="bold" if c.get("kind") != "kernel" else f"italic {MUTED}"),
            str(c.get("loc", 0)),
            str(len(c.get("modules", {}))),
            str(len(c.get("entrypoints", []))),
            bar(cohesion, 10, score_color(cohesion * 100)) + Text(f" {cohesion:.0%}", style=MUTED),
            c.get("home_module", ""),
        )
    console.print()
    console.print(table)

    gods = [f for f in ctx["files"] if f["is_god"]] or [f for f in ctx["files"] if f["contexts"] >= 3][:3]
    if gods:
        gt = Table(
            box=box.SIMPLE_HEAD,
            header_style=f"bold {MUTED}",
            title="Arquivos que misturam contextos",
            title_style="bold",
            title_justify="left",
            pad_edge=False,
        )
        gt.add_column("Arquivo")
        gt.add_column("Linhas", justify="right")
        gt.add_column("Coesão", justify="right")
        gt.add_column("Composição por contexto")
        for f in gods[:6]:
            gt.add_row(
                Text(f["file"], style=f"bold {CORAL}" if f["is_god"] else "bold"),
                str(f["loc"]),
                f"{f['cohesion']:.0%}",
                stacked(f["composition"], colors),
            )
        console.print(gt)

    plan = result.plan
    if plan.get("steps"):
        s = plan["summary"]
        body = Text.assemble(
            ("Plano: ", "bold"),
            (f"{s['steps']} passos", f"bold {PRIMARY}"),
            (" · ", MUTED),
            (f"{s['moves']} unidades", "bold"),
            (f" ({s.get('moved_loc', 0)} linhas)", MUTED),
            (" · ", MUTED),
            (f"{s['new_modules']} módulos novos", "bold"),
            (" · nota ", MUTED),
            (f"{score}", f"bold {sc}"),
            (" → ", MUTED),
            (f"{after}", f"bold {score_color(after or 0)}"),
        )
        console.print(Panel(body, box=box.ROUNDED, border_style=PRIMARY, padding=(0, 2)))
        for w in plan.get("warnings", [])[:5]:
            console.print(Text(f"  ⚠ {w}", style=AMBER))
    if result.parse_errors:
        console.print(
            Text(
                f"  ⚠ {len(result.parse_errors)} arquivo(s) com erro de sintaxe ignorado(s): "
                + ", ".join(result.parse_errors[:5]),
                style=AMBER,
            )
        )

    console.print()
    hints = Table.grid(padding=(0, 2))
    hints.add_column(style=f"bold {PRIMARY}")
    hints.add_column(style=MUTED)
    hints.add_row("modumap serve", "abre o painel visual no navegador")
    hints.add_row("modumap plan", "mostra o passo a passo da modularização")
    hints.add_row('modumap query "…"', "busca símbolos e contextos")
    hints.add_row("modumap impact <símbolo>", "o que é afetado ao mudar algo")
    console.print(
        Panel(
            hints,
            title="[bold]Próximos passos[/]",
            title_align="left",
            box=box.ROUNDED,
            border_style="#3A3D4F",
            padding=(0, 2),
        )
    )
    total = result.timings.get("total", 0)
    console.print(
        Text(f"  {result.files} arquivos em {total:.2f}s ({result.cached} do cache) · artefatos em {out}", style=MUTED)
    )
    console.print()


def _symbol_header(info: dict, colors: dict[str, str]) -> Text:
    color = colors.get(info.get("context", ""), MUTED)
    return Text.assemble(
        ("● ", color),
        (info["name"], "bold"),
        (f"  {info['kind']}", MUTED),
        *([(f" · {info['entrypoint']}", PRIMARY)] if info.get("entrypoint") else []),
        (f"\n  {info['file']}:{info['line']}", MUTED),
        ("  ·  ", MUTED),
        (info.get("context_label", ""), color),
    )


def cmd_query(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    res = ws.query(" ".join(args.text), limit=args.limit, include_tests=args.tests)
    if args.json:
        dump(res)
        return 0
    colors, _ = _ctx_maps(ws.contexts)
    if not res["results"]:
        console.print(Text("Nada encontrado.", style=MUTED))
        return 1
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MUTED}", pad_edge=False)
    table.add_column("", width=2)
    table.add_column("Símbolo")
    table.add_column("Tipo", style=MUTED)
    table.add_column("Onde", style=MUTED)
    table.add_column("Contexto")
    for r in res["results"]:
        if r["kind"] == "context":
            table.add_row(
                Text("◎", style=colors.get(r["id"])),
                Text(r["name"], style="bold"),
                "contexto",
                ", ".join(r["files"][:2]),
                Text(r["id"], style=colors.get(r["id"])),
            )
            continue
        table.add_row(
            Text("●", style=colors.get(r["context"], MUTED)),
            Text(r["name"], style="bold"),
            r["kind"] + (f" · {r['entrypoint']}" if r.get("entrypoint") else ""),
            f"{r['file']}:{r['line']}",
            Text(r["context_label"], style=colors.get(r["context"], MUTED)),
        )
    console.print(table)
    return 0


def cmd_where(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    node = _resolve_symbol(ws, args.symbol, args.json)
    info = ws.where(node)
    if args.json:
        dump(info)
        return 0
    colors, _ = _ctx_maps(ws.contexts)
    console.print(_symbol_header(info, colors))
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=MUTED)
    grid.add_column()
    grid.add_row("id", info["id"])
    if info.get("doc"):
        grid.add_row("doc", info["doc"])
    grid.add_row("linhas", f"{info['line']}–{info['end_line']} ({info['loc']})")
    grid.add_row("complexidade", str(info["complexity"]))
    grid.add_row("fan-in / out", f"{info['fan_in']} / {info['fan_out']}")
    if info.get("tested_by"):
        grid.add_row("testes", f"{info['tested_by']} referência(s)")
    if info.get("decorators"):
        grid.add_row("decorators", ", ".join("@" + d for d in info["decorators"]))
    if info.get("methods"):
        grid.add_row("métodos", ", ".join(info["methods"]))
    if info.get("composition"):
        grid.add_row("composição", ", ".join(f"{k} ({v})" for k, v in info["composition"].items()))
    if info.get("planned_move"):
        grid.add_row("plano", Text(f"→ {info['planned_move']['to_file']}", style=PRIMARY))
    console.print(Panel(grid, box=box.ROUNDED, border_style="#3A3D4F", padding=(0, 1)))
    return 0


def _relations(args: argparse.Namespace, direction: str) -> int:
    ws = _workspace(args)
    node = _resolve_symbol(ws, args.symbol, args.json)
    res = ws.callers(node) if direction == "in" else ws.callees(node)
    rows = res["callers" if direction == "in" else "callees"]
    if args.json:
        dump(res)
        return 0
    colors, _ = _ctx_maps(ws.contexts)
    console.print(_symbol_header(res["symbol"], colors))
    if not rows:
        console.print(Text("  (nenhuma relação)", style=MUTED))
        return 0
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MUTED}", pad_edge=False)
    table.add_column("", width=2)
    table.add_column("Quem usa" if direction == "in" else "Usa")
    table.add_column("Relação", style=PRIMARY)
    table.add_column("Onde", style=MUTED)
    table.add_column("Contexto")
    for r in rows:
        conf = "" if r["confidence"] == "resolved" else f" ({r['confidence']})"
        lines = ",".join(str(x) for x in r["lines"][:4])
        table.add_row(
            Text("●", style=colors.get(r["context"], MUTED)),
            Text(r["name"], style="bold" if r["kind"] != "module" else MUTED),
            r["relation"] + conf,
            f"{r['file']}" + (f":{lines}" if lines else ""),
            Text(r["context_label"], style=colors.get(r["context"], MUTED)),
        )
    console.print(table)
    return 0


def cmd_callers(args: argparse.Namespace) -> int:
    return _relations(args, "in")


def cmd_callees(args: argparse.Namespace) -> int:
    return _relations(args, "out")


def cmd_impact(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    node = _resolve_symbol(ws, args.symbol, args.json)
    res = ws.impact(node, depth=args.depth)
    if args.json:
        dump(res)
        return 0
    colors, _ = _ctx_maps(ws.contexts)
    label_to_id = {c["label"]: c["id"] for c in ws.contexts["contexts"]}
    console.print(_symbol_header(res["symbol"], colors))
    console.print(
        Text.assemble(
            ("  ", ""),
            (f"{res['affected']} símbolos afetados", "bold"),
            (f" em {len(res['by_context'])} contexto(s), até {res['depth']} níveis", MUTED),
        )
    )
    console.print()
    for label, items in res["by_context"].items():
        color = colors.get(label_to_id.get(label, ""), MUTED)
        console.print(Text.assemble(("● ", color), (label, f"bold {color}"), (f"  {len(items)}", MUTED)))
        for it in items[:12]:
            console.print(
                Text.assemble(
                    ("    " + "·" * it["distance"] + " ", MUTED),
                    (it["name"], ""),
                    (f"  {it['file']}:{it['line']}", MUTED),
                )
            )
        if len(items) > 12:
            console.print(Text(f"    … +{len(items) - 12}", style=MUTED))
    if res["entrypoints"]:
        console.print()
        console.print(
            Text("Entrypoints afetados: ", style="bold")
            + Text(", ".join(e["name"] for e in res["entrypoints"]), style=PRIMARY)
        )
    if res["tests"]:
        console.print(Text("Testes a rodar: ", style="bold") + Text(" ".join(res["tests"]), style=MUTED))
    if res["patch_strings"]:
        console.print(
            Text("Strings de patch: ", style="bold")
            + Text(", ".join(sorted({p["text"] for p in res["patch_strings"]})), style=AMBER)
        )
    return 0


def cmd_path(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    a = _resolve_symbol(ws, args.source, args.json)
    b = _resolve_symbol(ws, args.target, args.json)
    res = ws.path(a, b)
    if args.json:
        dump(res)
        return 0
    colors, _ = _ctx_maps(ws.contexts)
    if not res["path"]:
        console.print(Text("Sem caminho entre os dois símbolos.", style=MUTED))
        return 1
    if not res["directed"]:
        console.print(
            Text("Sem caminho direto de dependência; mostrando a ligação mais curta (sem direção).", style=AMBER)
        )
    for i, step in enumerate(res["path"]):
        via = f"  ─{step['via']}→" if i else ""
        console.print(
            Text.assemble(
                (via, MUTED),
                ("\n" if i else "", ""),
                ("  ● ", colors.get(step["context"], MUTED)),
                (step["name"], "bold"),
                (f"  {step['file']}:{step['line']}", MUTED),
            )
        )
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    colors, labels = _ctx_maps(ws.contexts)
    if not args.id:
        res = ws.contexts_overview()
        if args.json:
            dump(res)
            return 0
        table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MUTED}", pad_edge=False)
        for col, kw in (
            ("", {"width": 2}),
            ("Contexto", {}),
            ("id", {"style": MUTED}),
            ("LOC", {"justify": "right"}),
            ("Arquivos", {"justify": "right"}),
            ("Instab.", {"justify": "right"}),
            ("Depende de", {}),
        ):
            table.add_column(col, **kw)
        for c in res["contexts"]:
            deps = Text(", ").join(Text(labels.get(d, d), style=colors.get(d, MUTED)) for d in c["depends_on"][:4])
            table.add_row(
                Text("●", style=colors[c["id"]]),
                Text(labels[c["id"]], style="bold"),
                c["id"],
                str(c["loc"]),
                str(c["files"]),
                f"{c['instability']:.2f}" if c["instability"] is not None else "-",
                deps,
            )
        console.print(table)
        return 0
    res = ws.context_detail(args.id)
    if res is None:
        console.print(Text(f"Contexto '{args.id}' não encontrado. Rode `modumap context` para a lista.", style=CORAL))
        return 2
    if args.json:
        dump(res)
        return 0
    color = colors.get(res["id"], PRIMARY)
    console.print(
        Text.assemble(
            ("◎ ", color),
            (labels.get(res["id"], res["label"]), f"bold {color}"),
            (f"  {res['loc']} linhas · {len(res['members'])} unidades", MUTED),
        )
    )
    console.print(Text("  módulos: " + ", ".join(f"{k} ({v})" for k, v in res["modules"].items()), style=MUTED))
    if res["entrypoints"]:
        console.print(Text("\n  Entrypoints", style="bold"))
        for e in res["entrypoints"]:
            console.print(
                Text.assemble(
                    ("    ● ", color),
                    (e["name"], ""),
                    (f"  {e.get('entrypoint', '')} · {e['file']}:{e['line']}", MUTED),
                )
            )
    if res["public_api"]:
        console.print(Text("\n  Usado por outros contextos", style="bold"))
        for e in res["public_api"][:12]:
            console.print(Text.assemble(("    ← ", MUTED), (e["name"], ""), (f"  {e['uses_from_outside']}×", MUTED)))
    if res["depends_on"]:
        console.print(Text("\n  Depende de", style="bold"))
        for e in res["depends_on"][:12]:
            console.print(
                Text.assemble(
                    ("    → ", MUTED), (e["name"], colors.get(e["context"], "")), (f"  {e['context_label']}", MUTED)
                )
            )
    if res["tests"]:
        console.print(Text("\n  Testes: " + ", ".join(res["tests"]), style=MUTED))
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    plan = ws.plan
    if args.json:
        if args.step:
            step = next((s for s in plan.get("steps", []) if s["n"] == args.step), None)
            dump(step or {"error": "step_not_found"})
        else:
            dump(plan)
        return 0
    colors, labels = _ctx_maps(ws.contexts)
    if not plan.get("steps"):
        console.print(Text("Nenhum arquivo precisa ser dividido agora.", style=GREEN))
        return 0
    if args.step:
        step = next((s for s in plan["steps"] if s["n"] == args.step), None)
        if step is None:
            console.print(Text(f"Passo {args.step} não existe (1–{len(plan['steps'])}).", style=CORAL))
            return 2
        _print_step(step, colors)
        return 0
    s = plan["summary"]
    before = ws.contexts["metrics"]["score"]
    after = (plan.get("after") or {}).get("score", before)
    banner("plano de modularização (somente sugestão, nada é alterado)")
    console.print(
        Text.assemble(
            ("  nota ", MUTED),
            (str(before), f"bold {score_color(before)}"),
            (" → ", MUTED),
            (str(after), f"bold {score_color(after)}"),
            (f"   ·   estratégia {plan['strategy']}", MUTED),
            (f"   ·   {s['moves']} unidades, {s['new_modules']} módulos novos", MUTED),
        )
    )
    console.print()
    tree = Table(
        box=box.SIMPLE_HEAD,
        header_style=f"bold {MUTED}",
        title="Estrutura proposta",
        title_style="bold",
        title_justify="left",
        pad_edge=False,
    )
    tree.add_column("", width=2)
    tree.add_column("Arquivo")
    tree.add_column("Linhas", justify="right")
    tree.add_column("Contexto")
    for t in sorted(plan["targets"], key=lambda t: t["file"]):
        tree.add_row(
            Text("●", style=colors.get(t["context"], MUTED)),
            Text(t["file"], style="bold" if t["new"] else ""),
            str(t["loc"]),
            Text(labels.get(t["context"], t["context"]), style=colors.get(t["context"], MUTED)),
        )
    console.print(tree)
    steps = Table(
        box=box.SIMPLE_HEAD,
        header_style=f"bold {MUTED}",
        title="Passos",
        title_style="bold",
        title_justify="left",
        pad_edge=False,
    )
    steps.add_column("#", justify="right", style=f"bold {PRIMARY}")
    steps.add_column("Passo")
    steps.add_column("Linhas", justify="right", style=MUTED)
    steps.add_column("Testes", justify="right", style=MUTED)
    steps.add_column("Patches", justify="right", style=MUTED)
    for st in plan["steps"]:
        steps.add_row(
            str(st["n"]),
            st["title"],
            str(st.get("loc", "")) if st.get("loc") else "",
            str(len(st.get("tests", []))) if st.get("tests") else "",
            str(len(st.get("patch_updates", []))) if st.get("patch_updates") else "",
        )
    console.print(steps)
    for w in plan.get("warnings", []):
        console.print(Text(f"  ⚠ {w}", style=AMBER))
    console.print(
        Text(
            "  Detalhe de um passo: modumap plan <n>  ·  documento completo: .modumap/MODULARIZATION_PLAN.md",
            style=MUTED,
        )
    )
    return 0


def _print_step(step: dict, colors: dict[str, str]) -> None:
    console.print()
    console.print(Text.assemble((f" {step['n']} ", f"bold white on {PRIMARY}"), ("  ", ""), (step["title"], "bold")))
    console.print(Text(f"  {step.get('description', '')}", style=MUTED))
    if step.get("create"):
        console.print(Text("\n  Criar: ", style="bold") + Text(", ".join(step["create"]), style=GREEN))
    for mod in step.get("modules", []):
        table = Table(
            box=box.SIMPLE_HEAD,
            header_style=f"bold {MUTED}",
            title=mod["file"],
            title_style=f"bold {PRIMARY}",
            title_justify="left",
            pad_edge=False,
        )
        table.add_column("Unidade")
        table.add_column("Tipo", style=MUTED)
        table.add_column("De", style=MUTED)
        table.add_column("Linhas", justify="right", style=MUTED)
        for u in mod["units"]:
            table.add_row(u["name"], u["entrypoint"] or u["kind"], u["from_file"], f"{u['lines'][0]}–{u['lines'][1]}")
        console.print(table)
        if mod.get("header", "").strip():
            console.print(
                Panel(
                    Syntax(mod["header"].rstrip(), "python", theme="ansi_dark", background_color="default"),
                    title="imports sugeridos",
                    title_align="left",
                    box=box.ROUNDED,
                    border_style="#3A3D4F",
                )
            )
    for oc in step.get("origin_changes", []):
        if oc.get("add"):
            console.print(
                Panel(
                    Syntax("\n".join(oc["add"]), "python", theme="ansi_dark", background_color="default"),
                    title=f"em {oc['file']}",
                    title_align="left",
                    box=box.ROUNDED,
                    border_style="#3A3D4F",
                )
            )
    for key, title in (
        ("import_updates", "Atualizar imports"),
        ("attr_updates", "Atualizar acessos por atributo"),
        ("patch_updates", "Atualizar alvos de mock.patch"),
    ):
        items = step.get(key) or []
        if not items:
            continue
        console.print(Text(f"\n  {title}", style="bold"))
        for u in items[:30]:
            after = " | ".join(u["after"]) if isinstance(u["after"], list) else u["after"]
            where = f"{u['file']}:{u['line']}" if "line" in u else u["file"]
            console.print(
                Text.assemble(
                    ("    ", ""), (where, MUTED), ("  ", ""), (u["before"], CORAL), (" → ", MUTED), (after, GREEN)
                )
            )
        if len(items) > 30:
            console.print(Text(f"    … +{len(items) - 30}", style=MUTED))
    if step.get("tests"):
        console.print(Text("\n  Testes afetados: ", style="bold") + Text(", ".join(step["tests"]), style=MUTED))
    for r in step.get("risks", []):
        console.print(Text(f"  ⚠ {r}", style=AMBER))
    if step.get("validate"):
        console.print(
            Panel(
                Syntax("\n".join(step["validate"]), "bash", theme="ansi_dark", background_color="default"),
                title="validar",
                title_align="left",
                box=box.ROUNDED,
                border_style=GREEN,
            )
        )


def cmd_files(args: argparse.Namespace) -> int:
    ws = _workspace(args)
    files = ws.contexts.get("files", [])
    if args.json:
        dump(files)
        return 0
    colors, _ = _ctx_maps(ws.contexts)
    table = Table(box=box.SIMPLE_HEAD, header_style=f"bold {MUTED}", pad_edge=False)
    for col, kw in (
        ("Arquivo", {}),
        ("Linhas", {"justify": "right"}),
        ("Coesão", {"justify": "right"}),
        ("Ctx", {"justify": "right"}),
        ("Composição", {}),
    ):
        table.add_column(col, **kw)
    for f in files[: args.limit]:
        table.add_row(
            Text(f["file"], style=f"bold {CORAL}" if f["is_god"] else ""),
            str(f["loc"]),
            f"{f['cohesion']:.0%}",
            str(f["contexts"]),
            stacked(f["composition"], colors, 24),
        )
    console.print(table)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from modumap.server import serve

    ws = _workspace(args)
    banner("painel local (somente leitura, 127.0.0.1)")

    def ready(url: str) -> None:
        console.print(Text.assemble(("  ● ", GREEN), ("painel em ", ""), (url, f"bold underline {PRIMARY}")))
        console.print(Text("  Ctrl+C para encerrar", style=MUTED))

    try:
        serve(ws.out_dir, port=args.port, open_browser=not args.no_open, on_ready=ready)
    except FileNotFoundError:
        err.print(
            Text(
                "Build da UI não encontrado. Rode `npm run build` em web/ (instalação de desenvolvimento).", style=CORAL
            )
        )
        return 1
    except OSError as exc:
        err.print(Text(f"Não foi possível abrir a porta {args.port}: {exc.strerror}. Use --port.", style=CORAL))
        return 1
    return 0


AGENT_SPECIFIC_FILES = ("CLAUDE.md", "GEMINI.md")


def _out_rel(repo: Path, out: Path) -> str:
    try:
        return out.relative_to(repo).as_posix() or "."
    except ValueError:
        return out.as_posix()


def cmd_agents(args: argparse.Namespace) -> int:
    from modumap.report import agents_snippet, remove_agents_block, upsert_agents_block

    repo, out = _paths(args)
    snippet = agents_snippet(_out_rel(repo, out))
    if not (args.write or args.remove):
        sys.stdout.write(snippet)
        return 0
    if not repo.is_dir():
        err.print(Text(f"Diretório não encontrado: {repo}", style=CORAL))
        return 1
    target = (repo / args.file) if args.file else repo / "AGENTS.md"
    if args.remove:
        removed = remove_agents_block(target)
        if args.json:
            dump({"file": str(target), "status": "removed" if removed else "not_found"})
        else:
            msg = "bloco do modumap removido de" if removed else "nenhum bloco do modumap em"
            console.print(
                Text.assemble(
                    ("  ✓ " if removed else "  · ", GREEN if removed else MUTED),
                    (f"{msg} ", ""),
                    (str(target.relative_to(repo)), "bold"),
                )
            )
        return 0
    status = upsert_agents_block(target, snippet)
    if args.json:
        dump({"file": str(target), "status": status})
        return 0
    labels = {"created": "criado", "updated": "atualizado", "unchanged": "já estava atualizado"}
    console.print(
        Text.assemble(("  ✓ ", GREEN), (str(target.relative_to(repo)), "bold"), (f" {labels[status]}", MUTED))
    )
    if not (out / "REPORT.md").is_file():
        console.print(Text("  · rode `modumap analyze` para gerar os arquivos que o bloco referencia", style=AMBER))
    if not args.file:
        for name in AGENT_SPECIFIC_FILES:
            other = repo / name
            if other.is_file() and "AGENTS.md" not in other.read_text("utf-8", errors="replace"):
                console.print(
                    Text(
                        f"  · {name} existe e não menciona AGENTS.md: adicione a linha `@AGENTS.md` nele "
                        "ou rode `modumap agents --write --file " + name + "`",
                        style=AMBER,
                    )
                )
    return 0


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------
SYMBOL_HELP = (
    "função, classe, método, variável de módulo ou arquivo. Ex.: create_order, OrderService, "
    "OrderService.submit, _VALID_ACTIONS, src/main.py, services.orders, main:logger (id completo)"
)


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-C", "--repo", help="raiz do repositório (padrão: diretório atual)")
    common.add_argument("--out", help="diretório dos artefatos (padrão: <repo>/.modumap)")
    common.add_argument("--json", action="store_true", help="saída JSON (para agentes)")

    parser = argparse.ArgumentParser(
        prog="modumap", description="Mapa de contextos e plano de modularização para Python."
    )
    parser.add_argument("--version", action="version", version=f"modumap {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("analyze", parents=[common], help="analisa o repositório e gera os artefatos")
    p.add_argument("path", nargs="?", help="repositório (padrão: atual)")
    p.add_argument("-q", "--quiet", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("query", parents=[common], help="busca símbolos e contextos")
    p.add_argument(
        "text", nargs="+", metavar="texto", help="texto livre (palavras do nome, docstring, caminho ou contexto)"
    )
    p.add_argument("--limit", type=int, default=15)
    p.add_argument("--tests", action="store_true", help="incluir símbolos de teste")
    p.set_defaults(func=cmd_query)

    for name, func, helptext in (
        ("where", cmd_where, "onde está um símbolo"),
        ("callers", cmd_callers, "quem usa um símbolo"),
        ("callees", cmd_callees, "o que um símbolo usa"),
    ):
        p = sub.add_parser(name, parents=[common], help=helptext)
        p.add_argument("symbol", metavar="símbolo", help=SYMBOL_HELP)
        p.set_defaults(func=func)

    p = sub.add_parser("impact", parents=[common], help="o que é afetado se o símbolo mudar")
    p.add_argument("symbol", metavar="símbolo", help=SYMBOL_HELP)
    p.add_argument("--depth", type=int, default=4)
    p.set_defaults(func=cmd_impact)

    p = sub.add_parser("path", parents=[common], help="caminho de dependência entre dois símbolos")
    p.add_argument("source", metavar="origem", help=SYMBOL_HELP)
    p.add_argument("target", metavar="destino", help="outro símbolo, no mesmo formato")
    p.set_defaults(func=cmd_path)

    p = sub.add_parser("context", parents=[common], help="lista contextos ou detalha um")
    p.add_argument("id", nargs="?")
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("plan", parents=[common], help="plano de modularização")
    p.add_argument("step", nargs="?", type=int)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("files", parents=[common], help="arquivos por mistura de contextos")
    p.add_argument("--limit", type=int, default=25)
    p.set_defaults(func=cmd_files)

    p = sub.add_parser("serve", parents=[common], help="abre o painel visual local")
    p.add_argument("--port", type=int, default=7420)
    p.add_argument("--no-open", action="store_true", help="não abrir o navegador")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("agents", parents=[common], help="instruções para agentes (imprime ou grava no AGENTS.md)")
    p.add_argument("--write", action="store_true", help="cria/atualiza o bloco do modumap no AGENTS.md da raiz")
    p.add_argument("--remove", action="store_true", help="remove o bloco do modumap do arquivo")
    p.add_argument("--file", help="arquivo alvo relativo à raiz (padrão: AGENTS.md; ex.: CLAUDE.md, GEMINI.md)")
    p.set_defaults(func=cmd_agents)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        banner()
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
