"""Write analysis artifacts: JSON for the UI/agents and Markdown for humans/agents."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from modumap.config import Config
    from modumap.pipeline import AnalysisResult

ARTIFACTS = ("graph.json", "contexts.json", "plan.json")


def _dump(path: Path, data: dict, compact: bool = False) -> None:
    text = (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if compact
        else json.dumps(data, ensure_ascii=False, indent=1)
    )
    path.write_text(text, "utf-8")


def write_artifacts(cfg: Config, result: AnalysisResult) -> None:
    out = cfg.out_dir
    out.mkdir(parents=True, exist_ok=True)
    graph = result.graph.to_dict()
    graph["meta"]["timings"] = {k: round(v, 4) for k, v in result.timings.items()}
    _dump(out / "graph.json", graph, compact=True)
    _dump(out / "contexts.json", result.contexts)
    _dump(out / "plan.json", result.plan)
    (out / "REPORT.md").write_text(render_report(result), "utf-8")
    (out / "MODULARIZATION_PLAN.md").write_text(render_plan(result), "utf-8")
    (out / "AGENTS.md").write_text(agents_snippet(), "utf-8")
    gitignore = out / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text("cache.json\n", "utf-8")


def _ctx_labels(contexts: dict) -> dict[str, str]:
    domains = {d["id"]: d for d in contexts.get("domains", [])}
    labels = {}
    for c in contexts.get("contexts", []):
        dom = domains.get(c.get("domain", ""))
        if dom and len(dom["contexts"]) > 1:
            labels[c["id"]] = f"{dom['label']} › {c['label']}"
        else:
            labels[c["id"]] = c["label"]
    return labels


def render_report(result: AnalysisResult) -> str:
    g, ctx = result.graph, result.contexts
    m = ctx.get("metrics", {})
    t = m.get("totals", {})
    labels = _ctx_labels(ctx)
    lines = [
        f"# modumap · {g.meta.get('root', '')}",
        "",
        "> Mapa gerado por análise estática (AST). Leia este arquivo antes de explorar o código; use a CLI "
        "`modumap` para detalhes (veja o final).",
        "",
        f"- **Nota de modularidade:** {m.get('score', '?')}/100",
        f"- **Arquivos:** {t.get('files', 0)} de código, {t.get('test_files', 0)} de teste, {t.get('loc', 0)} linhas",
        f"- **Símbolos:** {t.get('functions', 0)} funções/métodos, {t.get('classes', 0)} classes, "
        f"{t.get('entrypoints', 0)} entrypoints",
        f"- **Contextos:** {t.get('contexts', 0)}" + (" + Shared Kernel" if t.get("has_kernel") else ""),
        f"- **God files:** {t.get('god_files', 0)} · **Ciclos de import:** {len(m.get('cycles', []))}",
        "",
        "## Contextos",
        "",
        "| Contexto | id | LOC | Arquivos principais | Entrypoints | Depende de |",
        "|---|---|---:|---|---:|---|",
    ]
    for c in ctx.get("contexts", []):
        mods = ", ".join(f"`{k}`" for k in list(c.get("modules", {}))[:3])
        deps = ", ".join(labels.get(x, x) for x in c.get("efferent", [])[:4])
        lines.append(
            f"| {labels[c['id']]} | `{c['id']}` | {c.get('loc', 0)} | {mods} | "
            f"{len(c.get('entrypoints', []))} | {deps} |"
        )
    gods = [f for f in ctx.get("files", []) if f["is_god"]]
    if gods:
        lines += ["", "## God files", ""]
        for f in gods:
            comp = ", ".join(f"{labels.get(k, k)} ({v})" for k, v in list(f["composition"].items())[:8])
            lines.append(
                f"- `{f['file']}`: {f['loc']} linhas, coesão {f['cohesion']:.0%}, {f['contexts']} contextos: {comp}"
            )
    eps: dict[str, list[str]] = defaultdict(list)
    for n in g.symbols():
        if n.entrypoint and n.entrypoint.get("kind") not in ("test", "fixture"):
            arg = f" `{n.entrypoint['arg']}`" if n.entrypoint.get("arg") else ""
            eps[n.context].append(f"`{n.qualname}` ({n.entrypoint['kind']}{arg}) em `{n.file}:{n.line}`")
    if eps:
        lines += ["", "## Entrypoints por contexto", ""]
        for cid, items in sorted(eps.items(), key=lambda kv: labels.get(kv[0], kv[0])):
            lines.append(f"**{labels.get(cid, cid)}**")
            lines += [f"- {i}" for i in sorted(items)]
            lines.append("")
    if m.get("cycles"):
        lines += ["## Ciclos de import", ""] + [f"- {' → '.join(c)}" for c in m["cycles"]] + [""]
    plan = result.plan
    if plan.get("steps"):
        after = plan.get("after") or {}
        lines += [
            "## Plano de modularização",
            "",
            f"{plan['summary']['moves']} unidades em {plan['summary']['files_to_split']} arquivo(s) → "
            f"{plan['summary']['new_modules']} módulos novos, {plan['summary']['steps']} passos. Nota prevista: "
            f"{m.get('score')} → {after.get('score')}. Detalhes em `MODULARIZATION_PLAN.md`.",
            "",
        ]
    lines += ["## Consultas", "", "```", *_CLI_HELP, "```", ""]
    return "\n".join(lines)


_CLI_HELP = [
    'modumap query "texto livre"      # busca símbolos/contextos por nome, docstring, caminho',
    "modumap where <símbolo>          # onde está, contexto, assinatura",
    "modumap callers <símbolo>        # quem usa",
    "modumap callees <símbolo>        # o que usa",
    "modumap impact <símbolo>         # o que é afetado se mudar/mover",
    "modumap path <A> <B>             # caminho de dependência",
    "modumap context [id]             # contextos e fronteiras",
    "modumap plan [passo]             # plano de modularização",
    "  (adicione --json para saída estruturada)",
    "",
    "<símbolo> = nome de função, classe, método, variável de módulo ou arquivo, como aparece no código:",
    "  create_order · OrderService · OrderService.submit · _VALID_ACTIONS · src/main.py · services.orders",
    "  Se o nome for ambíguo, o comando lista os ids completos (módulo:nome, ex.: main:logger); use um deles.",
    '  Sem saber o nome? `modumap query "palavras"` devolve os ids.',
]


AGENTS_START = "<!-- modumap:start -->"
AGENTS_END = "<!-- modumap:end -->"


def agents_snippet(out_rel: str = ".modumap") -> str:
    return "\n".join(
        [
            "## Navegação do código (modumap)",
            "",
            f"Este repositório tem um mapa de relações em `{out_rel}/`. Antes de buscar com grep:",
            "",
            f"1. Leia `{out_rel}/REPORT.md` para ver os contextos de domínio e onde ficam os entrypoints. "
            f"O plano de modularização está em `{out_rel}/MODULARIZATION_PLAN.md`.",
            "2. Use a CLI para perguntas pontuais (todas aceitam `--json`):",
            "",
            "```",
            *_CLI_HELP,
            "```",
            "",
            "3. Antes de mover ou renomear algo, rode `modumap impact <símbolo>`.",
            "4. Depois de mudanças estruturais, rode `modumap analyze` para atualizar o mapa.",
            "5. Se `modumap` não estiver instalado, leia os arquivos acima diretamente.",
            "",
        ]
    )


def upsert_agents_block(path: Path, snippet: str) -> str:
    """Insert or replace the modumap block in ``path``. Returns created | updated | unchanged.

    Only the text between the modumap markers is touched; the rest of the file is preserved.
    """
    block = f"{AGENTS_START}\n{snippet.rstrip()}\n{AGENTS_END}\n"
    if not path.exists():
        path.write_text(f"# AGENTS.md\n\n{block}", "utf-8")
        return "created"
    text = path.read_text("utf-8")
    start, end = text.find(AGENTS_START), text.find(AGENTS_END)
    if start != -1 and end > start:
        new = text[:start] + block + text[end + len(AGENTS_END) :].lstrip("\n")
    else:
        new = text.rstrip("\n") + "\n\n" + block
    if new == text:
        return "unchanged"
    path.write_text(new, "utf-8")
    return "updated"


def remove_agents_block(path: Path) -> bool:
    if not path.is_file():
        return False
    text = path.read_text("utf-8")
    start, end = text.find(AGENTS_START), text.find(AGENTS_END)
    if start == -1 or end < start:
        return False
    new = (text[:start].rstrip("\n") + "\n" + text[end + len(AGENTS_END) :].lstrip("\n")).strip("\n")
    if new in ("", "# AGENTS.md"):
        path.unlink()
    else:
        path.write_text(new + "\n", "utf-8")
    return True


def render_plan(result: AnalysisResult) -> str:
    plan, ctx = result.plan, result.contexts
    labels = _ctx_labels(ctx)
    m = ctx.get("metrics", {})
    lines = [f"# Plano de modularização · {result.graph.meta.get('root', '')}", ""]
    lines += [
        "> Sugestão gerada pelo modumap. Nada foi alterado no código. Linhas citadas se referem ao arquivo "
        "original, antes de qualquer passo.",
        "",
    ]
    if not plan.get("steps"):
        lines += ["Nenhum arquivo precisa ser dividido agora. 🎉", ""]
        lines += _observations(plan)
        return "\n".join(lines)
    after = plan.get("after") or {}
    s = plan["summary"]
    lines += [
        "## Resumo",
        "",
        f"- Estratégia: **{plan['strategy']}** "
        + (
            "(pacotes por camada, um módulo por contexto)"
            if plan["strategy"] == "layered"
            else "(um pacote por contexto)"
        ),
        f"- Arquivos a dividir: {', '.join('`' + o + '`' for o in plan['origins'])}",
        f"- {s['moves']} unidades ({s.get('moved_loc', 0)} linhas) para {s['new_modules']} módulos novos, "
        f"em {s['steps']} passos",
        f"- Nota: **{m.get('score')} → {after.get('score')}** (alinhamento {m.get('alignment', 0):.0%} → "
        f"{after.get('alignment', 0):.0%})",
    ]
    if plan.get("kernel_module"):
        lines.append(f"- Estado compartilhado extraído para `{plan['kernel_module']}`")
    lines += ["", "## Estrutura proposta", "", "```"]
    for t in sorted(plan["targets"], key=lambda t: t["file"]):
        flag = "novo" if t["new"] else "existente"
        lines.append(f"{t['file']:<55} {t['loc']:>5} linhas  [{labels.get(t['context'], t['context'])}] ({flag})")
    lines += ["```", ""]
    if plan.get("warnings"):
        lines += ["## Avisos", ""] + [f"- ⚠️ {w}" for w in plan["warnings"]] + [""]
    lines += [
        "## Regras usadas",
        "",
        "- Helpers e constantes acompanham quem os usa; tools/resources/rotas vão para a camada correspondente.",
        "- `mock.patch` precisa apontar para o módulo onde o nome é **procurado**, não onde foi definido. Por isso "
        "os patches de `origem.Nome` passam a ser `<novo_módulo>.Nome` para cada módulo que usa o nome.",
        "- Entrypoints registrados por decorator (ex.: `@mcp.tool()`) só existem se o módulo for importado: a "
        "origem passa a importar os módulos novos.",
        "- Reexports na origem mantêm imports antigos funcionando até o passo final.",
        "",
        "## Passos",
        "",
    ]
    for step in plan["steps"]:
        lines += [f"### {step['n']}. {step['title']}", "", step.get("description", ""), ""]
        if step.get("create"):
            lines += ["**Criar:** " + ", ".join(f"`{c}`" for c in step["create"]), ""]
        for mod in step.get("modules", []):
            lines += [f"**`{mod['file']}`**", "", "| Unidade | Tipo | Origem | Linhas |", "|---|---|---|---|"]
            for u in mod["units"]:
                kind = u["entrypoint"] or u["kind"]
                lines.append(f"| `{u['name']}` | {kind} | `{u['from_file']}` | {u['lines'][0]}–{u['lines'][1]} |")
            if mod.get("header", "").strip():
                lines += ["", "Cabeçalho de imports sugerido:", "", "```python", mod["header"].rstrip(), "```"]
            lines.append("")
        for oc in step.get("origin_changes", []):
            if oc.get("add"):
                lines += [f"**Em `{oc['file']}`:** remover as unidades acima e adicionar:", "", "```python"]
                lines += oc["add"] + ["```", ""]
        if step.get("import_updates"):
            lines += ["**Atualizar imports:**", ""]
            for u in step["import_updates"]:
                lines.append(f"- `{u['file']}:{u['line']}`: `{u['before']}` → `{u['after']}`")
            lines.append("")
        if step.get("attr_updates"):
            lines += ["**Atualizar acessos por atributo:**", ""]
            for u in step["attr_updates"][:40]:
                ln = ", ".join(str(x) for x in u["lines"][:6])
                lines.append(f"- `{u['file']}` (linhas {ln}): `{u['before']}` → `{u['after']}`")
            lines.append("")
        if step.get("patch_updates"):
            lines += ["**Atualizar alvos de `mock.patch`:**", ""]
            for u in step["patch_updates"]:
                after_txt = " ou ".join(f"`{a}`" for a in u["after"])
                lines.append(f'- `{u["file"]}` ({u["count"]}×): `"{u["before"]}"` → {after_txt}')
            lines.append("")
        if step.get("tests"):
            lines += ["**Testes afetados:** " + ", ".join(f"`{t}`" for t in step["tests"]), ""]
        if step.get("risks"):
            lines += ["**Riscos:**", ""] + [f"- {r}" for r in step["risks"]] + [""]
        if step.get("validate"):
            lines += ["**Validar:**", "", "```bash"] + step["validate"] + ["```", ""]
    lines += _observations(plan)
    return "\n".join(lines)


def _observations(plan: dict) -> list[str]:
    obs = plan.get("observations", [])
    if not obs:
        return []
    return ["## Observações", ""] + [f"- {o['message']}" for o in obs] + [""]
