import { ArrowRight, Flame, Ghost } from "lucide-react";
import { useState } from "react";
import { ScoreRing, Stack } from "../components/ui";
import { fmt, type Model, pct, scoreColor, tint } from "../lib/model";
import type { View } from "../lib/types";

interface Props {
  model: Model;
  ctxSel?: string;
  onContext: (id: string) => void;
  onView: (v: View) => void;
  onFile: (module: string) => void;
  onNode: (id: string) => void;
}

export function Overview({ model, ctxSel, onContext, onView, onFile, onNode }: Props) {
  const m = model.ctx.metrics;
  const t = m.totals;
  const after = model.plan.after?.score ?? null;
  const god = model.ctx.files.find((f) => f.is_god) ?? model.ctx.files[0];
  const domains = new Map(model.ctx.domains.map((d) => [d.id, d]));
  const [quick, setQuick] = useState(0);
  const quickItems = [
    { label: "God files", count: t.god_files, go: () => onView("files") },
    { label: "Ciclos de import", count: m.cycles.length, go: () => onView("files") },
    { label: "Entrypoints", count: t.entrypoints, go: () => onView("graph") },
    { label: "Possível código morto", count: m.dead_code.length, go: () => onView("files") },
    { label: "Relações inferidas", count: t.ambiguous_edges, go: () => onView("graph") },
  ];
  const hotspots = [...model.ctx.files].sort((a, b) => b.hotspot - a.hotspot).slice(0, 6);
  const ordered = [...model.ctx.contexts].sort((a, b) => (a.kind === "kernel" ? 1 : 0) - (b.kind === "kernel" ? 1 : 0) || b.loc - a.loc);

  return (
    <>
      <div className="grid-2">
        <section className="card hero">
          <div className="score-wrap">
            <ScoreRing value={m.score} color={scoreColor(m.score)} after={after} />
            <div className="center">
              <div>
                <b style={{ color: "var(--ink)" }}>{m.score}</b>
                <span>nota de modularidade</span>
              </div>
            </div>
          </div>
          <div style={{ minWidth: 0 }}>
            <p className="title">Saúde do repositório</p>
            <div className="meta">
              {t.files} arquivos · {fmt(t.functions)} funções · {t.classes} classes · alinhamento {pct(m.alignment)}
            </div>
            {after != null && (
              <span className="after-chip">
                após o plano <b style={{ color: scoreColor(after) }}>{after}</b>
                <ArrowRight size={12} />
              </span>
            )}
            {god && (
              <div style={{ marginTop: 18 }}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <button className="link" style={{ color: "var(--ink)", fontWeight: 600, fontSize: 13 }} onClick={() => onFile(god.module)}>
                    {god.file}
                  </button>
                  <span className="meta">
                    {fmt(god.loc)} linhas · {god.contexts} contextos · coesão {pct(god.cohesion)}
                  </span>
                </div>
                <div style={{ marginTop: 8 }}>
                  <Stack composition={god.composition} model={model} thick onPick={onContext} />
                </div>
              </div>
            )}
            <div className="kpis">
              <div className="kpi">
                <b>{t.entrypoints}</b>
                <span>entrypoints</span>
              </div>
              <div className="kpi">
                <b>{t.contexts}</b>
                <span>contextos</span>
              </div>
              <div className={`kpi${t.god_files ? " alert" : ""}`}>
                <b>{t.god_files}</b>
                <span>god files</span>
              </div>
            </div>
          </div>
        </section>
        <section className="card flush">
          <div className="quick-list">
            {quickItems.map((q, i) => (
              <button
                key={q.label}
                className={`quick-item${quick === i ? " active" : ""}`}
                onMouseEnter={() => setQuick(i)}
                onClick={q.go}
              >
                {quick !== i && <span className="chev">›</span>}
                {q.label}
                <span className="count">{q.count}</span>
              </button>
            ))}
          </div>
        </section>
      </div>

      <div className="section-title">
        Contextos
        <span className="muted" style={{ fontSize: 12 }}>
          {model.ctx.domains.length} domínios
        </span>
        <span className="spacer" />
        <button className="link" onClick={() => onView("contexts")}>
          Ver mapa <ArrowRight size={14} />
        </button>
      </div>
      <div className="grid-cards">
        {ordered.map((c) => {
          const color = model.color(c.id);
          const mods = Object.keys(c.modules);
          const dom = domains.get(c.domain);
          return (
            <button key={c.id} className={`card ctx-card${ctxSel === c.id ? " selected" : ""}`} onClick={() => onContext(c.id)}>
              <div className="row">
                <div className="bubbles">
                  {mods.slice(0, 3).map((mod, i) => (
                    <span key={mod} className="bubble" style={{ background: tint(color, 1 - i * 0.25) }} title={mod} />
                  ))}
                  {mods.length > 3 && <span className="bubble more">+{mods.length - 3}</span>}
                </div>
                <span className="dots">··</span>
              </div>
              <div>
                <h3>{c.label}</h3>
                <div className="by">
                  {c.kind === "kernel" ? (
                    "compartilhado entre domínios"
                  ) : (
                    <>
                      Domínio <b>{dom?.label ?? c.label}</b>
                    </>
                  )}
                </div>
              </div>
              <div className="ctx-stats">
                <span>
                  <b>{fmt(c.loc)}</b> linhas
                </span>
                <span>
                  <b>{c.entrypoints.length}</b> entry
                </span>
                <span>
                  <b>{pct(c.cohesion ?? 1)}</b> coesão
                </span>
              </div>
            </button>
          );
        })}
      </div>

      <div className="grid-2" style={{ gridTemplateColumns: "minmax(0,1fr) minmax(0,1fr)" }}>
        <section className="card">
          <div className="row">
            <Flame size={16} color="var(--coral)" />
            <h3 style={{ margin: 0 }}>Hotspots</h3>
            <span className="meta" style={{ marginLeft: "auto" }}>
              complexidade{m.churn_available ? " × mudanças (12 meses)" : ""}
            </span>
          </div>
          <div className="list" style={{ marginTop: 8 }}>
            {hotspots.map((f) => (
              <button key={f.module} className="list-row" style={{ textAlign: "left" }} onClick={() => onFile(f.module)}>
                <span className="name">{f.file}</span>
                <span className="meta">
                  {fmt(f.loc)} linhas{f.churn?.commits ? ` · ${f.churn.commits} commits` : ""}
                </span>
                <span style={{ gridColumn: "1 / -1" }}>
                  <Stack composition={f.composition} model={model} />
                </span>
              </button>
            ))}
          </div>
        </section>
        <section className="card">
          <div className="row">
            <Ghost size={16} color="var(--muted)" />
            <h3 style={{ margin: 0 }}>Sem uso aparente</h3>
            <span className="meta" style={{ marginLeft: "auto" }}>
              ninguém referencia (confira antes de remover)
            </span>
          </div>
          <div className="list" style={{ marginTop: 8 }}>
            {m.dead_code.slice(0, 7).map((d) => {
              const n = model.nodes.get(d.id);
              return (
                <button key={d.id} className="list-row" style={{ textAlign: "left" }} onClick={() => onNode(d.id)}>
                  <span className="name">{n?.qualname ?? d.id}</span>
                  <span className="meta">{d.only_tests ? "só testes" : `${d.loc} linhas`}</span>
                  <span className="meta" style={{ gridColumn: "1 / -1" }}>
                    {d.file}:{d.line}
                  </span>
                </button>
              );
            })}
            {!m.dead_code.length && <div className="empty">Nada por aqui.</div>}
          </div>
        </section>
      </div>
    </>
  );
}
