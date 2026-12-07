# modumap

Mapa de contextos e plano de modularização para repositórios Python que cresceram como monólitos.

O modumap lê o código com o parser `ast` da stdlib (nunca importa nem executa nada) e entrega três coisas:

1. **Mapa de relações:** quem chama, importa, herda ou usa o tipo de quem, com arquivo, linha e grau de confiança em cada relação.
2. **Contextos:** grupos de funções e classes que formam um bounded context candidato ("círculos de relações"), agrupados em domínios, mais um *Shared Kernel* com o que é usado por vários domínios.
3. **Plano de modularização:** para cada arquivo que mistura contextos, define o destino de cada função ou classe, os imports do novo módulo, os imports e `mock.patch` que precisam mudar, os testes afetados e a ordem segura dos passos. **É só sugestão: nada é alterado.**

## Instalação (uma vez, global)

Requer o [uv](https://docs.astral.sh/uv/). Ele baixa um Python compatível (3.11+) se a máquina não tiver. A UI já vem compilada dentro do pacote, então não é preciso ter Node.

```bash
# 1. uv (pule se já tiver)
curl -LsSf https://astral.sh/uv/install.sh | sh      # ou: brew install uv

# 2. modumap, fixado na release
uv tool install "git+https://github.com/Lima-Developer/modumap@v1.0.0.dev1"

modumap --version
```

Para atualizar para outra release, troque a tag e use `--reinstall`. Para remover: `uv tool uninstall modumap`.

> **Versão:** `1.0.0.devN` são snapshots (pré-releases) da 1.0.0. O Python não aceita o sufixo `-SNAPSHOT` (PEP 440); `.devN` é o equivalente.

## Uso

Dentro de qualquer repositório Python:

```bash
modumap analyze            # analisa e grava .modumap/ (≈0,3 s em ~6 mil linhas)
modumap serve              # painel visual em http://127.0.0.1:7420 (somente leitura)
modumap plan               # passos da modularização; modumap plan 3 detalha o passo 3
```

| Comando | O que faz |
|---|---|
| `modumap analyze [repo] [--out DIR]` | Gera os artefatos. Reaproveita o cache de arquivos não alterados. |
| `modumap query "texto"` | Busca BM25 por nome, docstring, caminho, URI de resource e contexto. |
| `modumap where <símbolo>` | Local, contexto, métricas e destino no plano. |
| `modumap callers <símbolo>` / `callees <símbolo>` | Quem usa / o que usa. |
| `modumap impact <símbolo> [--depth N]` | O que é afetado ao mudar algo: símbolos por contexto, entrypoints, testes e strings de `patch`. |
| `modumap path <A> <B>` | Caminho de dependência entre dois símbolos. |
| `modumap context [id]` | Lista os contextos ou detalha um (API pública, dependências, testes). |
| `modumap files` | Arquivos ordenados por mistura de contextos. |
| `modumap plan [n]` | Plano completo ou um passo. |
| `modumap serve [--port N]` | Painel local. |
| `modumap agents [--write] [--file F] [--remove]` | Imprime as instruções para agentes. Com `--write`, cria ou atualiza um bloco marcado no `AGENTS.md` da raiz, sem tocar no resto do arquivo. |

Todos os comandos aceitam `-C <repo>`, `--out <dir>` e `--json`.

### O que é `<símbolo>`

É qualquer coisa definida no código que o modumap mapeou: um arquivo, uma classe, uma função, um método ou uma variável de módulo. Você passa o nome, do jeito que aparece no código.

| Você quer consultar | Exemplo de `<símbolo>` | Exemplo de comando |
|---|---|---|
| Uma função | `create_order` | `modumap callers create_order` |
| Uma classe | `OrderService` | `modumap impact OrderService` |
| Um método | `OrderService.submit` (ou só `submit`, se for único) | `modumap callees OrderService.submit` |
| Uma variável de módulo (constante, instância) | `_VALID_ACTIONS` | `modumap callers _VALID_ACTIONS` |
| Um arquivo, pelo caminho | `src/main.py` | `modumap impact src/main.py` |
| Um arquivo, pelo nome de módulo Python | `services.orders` | `modumap callers services.orders` |

Quando o nome existe em mais de um lugar (por exemplo, `logger` ou `__init__`), o comando lista as opções com o **id completo** no formato `módulo:nome`, como `main:logger` ou `services.orders:OrderService.__init__`. Use esse id para ser exato. O mesmo vale quando um nome coincide com um arquivo: `config` é o arquivo `config.py`; a variável `config` dentro de `main.py` é `main:config`.

Se você não sabe o nome exato, comece por `modumap query "palavras"`. O `query` aceita texto livre (não um símbolo) e devolve os ids prontos para usar nos outros comandos.

## Uso por agentes

O modumap não depende de modelo nem de IDE. Qualquer agente com acesso ao terminal pode:

1. ler `.modumap/REPORT.md`, uma visão curta dos contextos e entrypoints;
2. chamar a CLI com `--json` para perguntas pontuais;
3. rodar `modumap impact <símbolo>` antes de mover ou renomear algo (veja [o que é `<símbolo>`](#o-que-é-símbolo)).

```bash
modumap analyze
modumap agents --write      # cria/atualiza o bloco do modumap no AGENTS.md da raiz
```

O `AGENTS.md` é o padrão aberto lido pela maioria dos agentes (Codex, Cursor, GitHub Copilot, Claude Code, entre outros), então um único arquivo serve para qualquer modelo. O comando só mexe no trecho entre `<!-- modumap:start -->` e `<!-- modumap:end -->`; rodar de novo atualiza o bloco, e `--remove` tira.

Para ferramentas que leem outro arquivo, use `--file`: `modumap agents --write --file CLAUDE.md` ou `--file GEMINI.md`. Se um `CLAUDE.md` ou `GEMINI.md` existir e não citar o `AGENTS.md`, o comando avisa.

## Artefatos (`.modumap/`)

| Arquivo | Conteúdo |
|---|---|
| `graph.json` | Nós (módulos, classes, funções, métodos, variáveis) e arestas com evidência |
| `contexts.json` | Contextos, domínios, acoplamento, métricas por arquivo e nota |
| `plan.json` | Plano estruturado (consumido pela UI e por agentes) |
| `REPORT.md` | Resumo para humanos e agentes |
| `MODULARIZATION_PLAN.md` | Plano detalhado, passo a passo |
| `AGENTS.md` | Snippet de instruções |
| `cache.json` | Cache incremental (ignorado pelo `.gitignore` gerado) |

## Como os contextos são formados

- **Unidades:** funções e classes de topo e variáveis de módulo. Métodos acompanham a classe.
- **Sinais combinados:**
  - **Estrutural:** chamadas, herança, uso de tipo e leitura de global. Dependências exclusivas (um helper usado por uma única função) ganham peso extra, e hubs são atenuados.
  - **Léxico:** tokens de nomes, caminhos, docstrings, banners de seção (`# ---- Tools ----`) e URIs de resources.
  - **Proximidade no arquivo:** definições vizinhas na mesma seção.
- **Algoritmo:** Louvain com seed fixo, então o resultado é reproduzível. Quando há mais de 6 contextos, eles são agrupados em domínios pelas dependências entre eles.
- **Shared Kernel:** o que é usado por vários contextos de domínios diferentes, como a instância `mcp`, a `config` e decorators transversais.

### Nota de modularidade (0–100)

| Peso | Componente |
|---:|---|
| 40 | Alinhamento: quanto de cada arquivo pertence ao contexto dominante dele |
| 20 | Linhas fora de god files |
| 20 | Dependências que ficam dentro do próprio contexto |
| 10 | Ausência de ciclos de import |
| 10 | Linhas em arquivos com até 600 linhas |

## Configuração (opcional)

`modumap.toml` na raiz do repositório, ou `[tool.modumap]` no `pyproject.toml`:

```toml
source_roots = ["src"]          # além de pytest pythonpath e src/, detectados sozinhos
exclude = ["**/migrations/**"]
tests = ["test_*.py", "**/tests/**"]

[clustering]
resolution = 1.0                # >1 gera contextos menores
min_context_size = 3

[contexts.rename]
"billing-invoice" = "Faturamento"

[contexts.pin]                  # força unidades para um contexto (glob no id)
"Autenticação" = ["main:_exchange_token", "services.auth_*"]

[plan]
strategy = "auto"               # auto | layered | by-context
god_file_loc = 500
```

## Desenvolvimento

```bash
uv venv && uv pip install -e ".[dev]"
.venv/bin/pytest
cd web && npm install && npm run build   # gera src/modumap/web_dist
# UI com hot reload: em um terminal `modumap serve --no-open`, em outro `cd web && npm run dev`
```

Estrutura:

```
src/modumap/
  scanner.py           arquivos .py e nomes de módulo (git ls-files quando disponível)
  extract/             visitor AST, plugins de framework (FastMCP, FastAPI/Flask, Click/Typer, Celery, pytest)
  graph/               modelo e resolução de nomes entre arquivos
  analysis/            clustering, métricas e nota
  suggest/planner.py   plano de modularização
  agent/               consultas e busca BM25
  cli.py · server.py · report.py
web/                   React + Vite + D3
```

## Limitações conhecidas

- A análise é estática. Chamadas dinâmicas (`getattr`, injeção por string, monkeypatch) não são vistas. Relações deduzidas só pelo nome de método aparecem como `ambiguous`.
- Os nomes de contexto são gerados a partir dos tokens dominantes. Use `[contexts.rename]` para dar nomes de negócio.
- O plano não aplica mudanças. Revise cada passo e rode a suíte de testes entre eles.

## Segurança

- O código analisado nunca é importado nem executado. Só arquivos `*.py` e `pyproject.toml` são lidos; `.env*`, `.venv` e similares ficam de fora.
- O `serve` escuta apenas em `127.0.0.1`, responde só a GET, serve apenas os três JSONs de dados e o build da UI (com proteção contra path traversal) e envia CSP restritiva.
- Sem telemetria e sem chamadas de rede.
