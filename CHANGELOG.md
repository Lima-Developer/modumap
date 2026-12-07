# Changelog

## 1.0.0.dev1 (snapshot) · 2026-12-02

- `modumap agents --write` cria ou atualiza um bloco marcado no `AGENTS.md` da raiz (idempotente, preserva o resto do arquivo). `--file` escolhe outro arquivo (ex.: `CLAUDE.md`) e `--remove` tira o bloco.
- Documentação do que é `<símbolo>` (função, classe, método, variável de módulo ou arquivo, com exemplos e ids `módulo:nome`) no README, no bloco do `AGENTS.md` e no `--help` da CLI.

## 1.0.0.dev0 (snapshot) · 2026-12-02

Primeira snapshot pública.

- Análise estática via `ast` (o código analisado nunca é importado nem executado), com cache incremental.
- Resolução de imports entre arquivos (`src/`, `pythonpath` do pytest, reexports em `__init__.py`, imports relativos e tardios) e inferência de tipos por anotação e construtor.
- Detecção de entrypoints: FastMCP, FastAPI/Flask/Starlette, Click/Typer, Celery e pytest.
- Contextos de domínio (Louvain determinístico com sinais estruturais, léxicos e de proximidade), domínios e Shared Kernel.
- Métricas por arquivo e contexto, god files, ciclos de import, possível código morto e nota de modularidade.
- Plano de modularização (só sugestão): destino por unidade, extração do estado compartilhado, simulação de ciclos, cabeçalhos de import, atualizações de imports e `mock.patch`, testes afetados e validação por passo.
- CLI com `rich` e saída `--json` para agentes: `analyze`, `query`, `where`, `callers`, `callees`, `impact`, `path`, `context`, `files`, `plan`, `serve`, `agents`.
- Painel local em React (127.0.0.1, somente leitura).
