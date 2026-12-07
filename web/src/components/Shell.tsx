import { ArrowRight, Boxes, FileCode2, LayoutGrid, ListChecks, Moon, Orbit, Search, Share2, Sun, SunMedium } from "lucide-react";
import type { ReactNode } from "react";
import { fmt, type Model, tint } from "../lib/model";
import type { View } from "../lib/types";
import { Logo, initials } from "./ui";

const VIEWS: { id: View; label: string; icon: ReactNode }[] = [
  { id: "overview", label: "Visão geral", icon: <LayoutGrid size={18} /> },
  { id: "contexts", label: "Mapa de contextos", icon: <Orbit size={18} /> },
  { id: "graph", label: "Relações", icon: <Share2 size={18} /> },
  { id: "files", label: "Arquivos", icon: <FileCode2 size={18} /> },
  { id: "plan", label: "Modularização", icon: <ListChecks size={18} /> },
];

export function Rail({ view, onView, model }: { view: View; onView: (v: View) => void; model: Model }) {
  return (
    <nav className="rail" aria-label="Navegação">
      <div className="logo">
        <Logo />
      </div>
      {VIEWS.map((v) => (
        <button key={v.id} className={`rail-btn${view === v.id ? " active" : ""}`} title={v.label} onClick={() => onView(v.id)}>
          {v.icon}
        </button>
      ))}
      <div className="rail-spacer" />
      <div className="repo-avatar" title={model.graph.meta.root}>
        {model.graph.meta.root.slice(0, 1).toUpperCase()}
      </div>
    </nav>
  );
}

export function Menu({
  model,
  view,
  onView,
  ctxSel,
  onContext,
}: {
  model: Model;
  view: View;
  onView: (v: View) => void;
  ctxSel?: string;
  onContext: (id: string) => void;
}) {
  const steps = model.plan.steps?.length ?? 0;
  const t = model.ctx.metrics.totals;
  return (
    <aside className="menu">
      <div className="brand">
        modumap
        <small>{model.graph.meta.root}</small>
      </div>
      <div className="menu-label">VISÃO</div>
      {VIEWS.slice(0, 3).map((v) => (
        <button key={v.id} className={`menu-item${view === v.id ? " active" : ""}`} onClick={() => onView(v.id)}>
          {v.icon}
          <span className="grow">{v.label}</span>
        </button>
      ))}
      <div className="menu-label muted">ANÁLISE</div>
      <button className={`menu-item${view === "files" ? " active" : ""}`} onClick={() => onView("files")}>
        <FileCode2 size={18} />
        <span className="grow">Arquivos</span>
        {t.god_files > 0 && <span className="badge">{t.god_files} god</span>}
      </button>
      <button className={`menu-item${view === "plan" ? " active" : ""}`} onClick={() => onView("plan")}>
        <ListChecks size={18} />
        <span className="grow">Modularização</span>
        {steps > 0 && <span className="badge blue">{steps} passos</span>}
      </button>
      <div className="menu-label muted">CONTEXTOS</div>
      {model.ctx.contexts.map((c) => (
        <button key={c.id} className={`menu-item${ctxSel === c.id ? " active" : ""}`} onClick={() => onContext(c.id)} title={model.label(c.id)}>
          <span className="dot" style={{ background: model.color(c.id), boxShadow: `0 0 0 4px ${tint(model.color(c.id), 0.12)}` }} />
          <span className="grow">{model.label(c.id)}</span>
        </button>
      ))}
    </aside>
  );
}

function greeting(): { text: string; icon: ReactNode } {
  const h = new Date().getHours();
  if (h < 12) return { text: "Bom dia", icon: <SunMedium size={16} color="#F5A524" /> };
  if (h < 18) return { text: "Boa tarde", icon: <Sun size={16} color="#F5A524" /> };
  return { text: "Boa noite", icon: <Moon size={16} color="#B7B9C9" /> };
}

export function Header({ model, title, onSearch }: { model: Model; title?: string; onSearch: () => void }) {
  const g = greeting();
  const when = new Date(model.graph.meta.generated_at.replace(/([+-]\d{2})(\d{2})$/, "$1:$2"));
  return (
    <header className="header">
      <div>
        <h1>
          {title ?? (
            <>
              {g.text}! <b>{model.graph.meta.root}</b>
            </>
          )}
        </h1>
        <div className="sub">
          {fmt(model.ctx.metrics.totals.loc)} linhas · analisado {isNaN(when.getTime()) ? "" : when.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" })}
        </div>
      </div>
      {!title && g.icon}
      <div className="spacer" />
      <span className="kbd">⌘K</span>
      <button className="round-btn" onClick={onSearch} title="Buscar (⌘K)">
        <Search size={17} />
      </button>
    </header>
  );
}

export function RightPanel({ model, ctxId, onOpen, onContext }: { model: Model; ctxId?: string; onOpen: (id: string) => void; onContext: (id: string) => void }) {
  const ctx = model.contexts.get(ctxId ?? "") ?? model.ctx.contexts[0];
  if (!ctx) return <aside className="panel" />;
  const color = model.color(ctx.id);
  const related = [...new Set([...(ctx.efferent ?? []), ...(ctx.afferent ?? [])])];
  const shown = related.slice(0, 7);
  const cx = 125;
  const cy = 105;
  const coupling = new Map<string, number>();
  for (const c of model.ctx.coupling) {
    if (c.source === ctx.id) coupling.set(c.target, (coupling.get(c.target) ?? 0) + c.weight);
    if (c.target === ctx.id) coupling.set(c.source, (coupling.get(c.source) ?? 0) + c.weight);
  }
  const maxW = Math.max(1, ...coupling.values());
  return (
    <aside className="panel">
      <div className="panel-head">
        <div style={{ flex: 1 }}>
          <h2>Contexto em foco</h2>
          <p>
            {ctx.kind === "kernel"
              ? "Código usado por vários contextos: estado da aplicação, decorators e configuração."
              : `Faz fronteira com ${related.length} contexto(s). Clique em um vizinho para trocar o foco.`}
          </p>
        </div>
        <button className="link" onClick={() => onOpen(ctx.id)} title="Abrir no mapa">
          <ArrowRight size={16} />
        </button>
      </div>
      <div className="spot">
        <svg width="92" height="92" style={{ position: "absolute", inset: 0 }}>
          <circle cx="46" cy="46" r="42" fill="none" stroke={tint(color, 0.15)} strokeWidth="5" />
          <circle cx="46" cy="46" r="42" fill="none" stroke={color} strokeWidth="5" strokeLinecap="round" strokeDasharray={`${2 * Math.PI * 42 * (ctx.cohesion ?? 1)} 999`} transform="rotate(-90 46 46)" />
        </svg>
        <div className="face" style={{ background: `linear-gradient(135deg, ${tint(color, 0.75)}, ${color})` }}>
          {ctx.kind === "kernel" ? <Boxes size={24} /> : initials(ctx.label)}
        </div>
      </div>
      <div className="spot-name">{model.label(ctx.id)}</div>
      <div className="spot-meta">
        {fmt(ctx.loc)} linhas · {ctx.files} arquivos · {ctx.entrypoints.length} entrypoints
      </div>
      <div className="chips">
        <span className="chip">coesão {Math.round((ctx.cohesion ?? 1) * 100)}%</span>
        <span className="chip">instab. {(ctx.instability ?? 0).toFixed(2)}</span>
      </div>
      <div className="floor" />
      <div className="orbit">
        <svg width="250" height="230" style={{ position: "absolute", inset: 0, overflow: "visible" }}>
          {shown.map((id, i) => {
            const a = (i / Math.max(shown.length, 1)) * Math.PI * 2 - Math.PI / 2;
            const x = cx + Math.cos(a) * 92;
            const y = cy + Math.sin(a) * 78;
            const w = 0.6 + ((coupling.get(id) ?? 0) / maxW) * 3;
            return (
              <line key={id} x1={cx} y1={cy} x2={x} y2={y} stroke="#C9CCE0" strokeWidth={w} />
            );
          })}
        </svg>
        <div
          style={{ position: "absolute", left: cx - 22, top: cy - 22, width: 44, height: 44, borderRadius: "50%", background: color, border: "4px solid #fff", boxShadow: "0 8px 20px rgba(0,0,0,.15)" }}
          title={ctx.label}
        />
        {shown.map((id, i) => {
          const a = (i / Math.max(shown.length, 1)) * Math.PI * 2 - Math.PI / 2;
          const x = cx + Math.cos(a) * 92;
          const y = cy + Math.sin(a) * 78;
          const c = model.contexts.get(id);
          return (
            <button
              key={id}
              onClick={() => onContext(id)}
              title={model.label(id)}
              style={{
                position: "absolute", left: x - 16, top: y - 16, width: 32, height: 32, borderRadius: "50%", border: "3px solid #fff",
                background: model.color(id), color: "#fff", fontSize: 10, fontWeight: 600, boxShadow: "0 6px 14px rgba(0,0,0,.12)",
              }}
            >
              {c?.kind === "kernel" ? "K" : initials(c?.label ?? id)}
            </button>
          );
        })}
        {related.length > shown.length && (
          <div style={{ position: "absolute", right: 0, bottom: 20 }} className="bubble more">
            +{related.length - shown.length}
          </div>
        )}
      </div>
      <button className="fab" onClick={() => onOpen(ctx.id)} title="Ver no mapa de contextos">
        <Orbit size={20} />
      </button>
    </aside>
  );
}
