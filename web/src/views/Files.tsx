import { AlertTriangle, Layers } from "lucide-react";
import { useMemo, useState } from "react";
import { Stack } from "../components/ui";
import { fmt, type Model, pct } from "../lib/model";

interface Props {
  model: Model;
  fileSel?: string;
  onFile: (module: string) => void;
  onNode: (id: string) => void;
}

export function Files({ model, fileSel, onFile, onNode }: Props) {
  const [filter, setFilter] = useState<"mixed" | "all">("mixed");
  const files = useMemo(() => {
    const list = filter === "mixed" ? model.ctx.files.filter((f) => f.contexts >= 2) : [...model.ctx.files].sort((a, b) => a.file.localeCompare(b.file));
    return list.length ? list : model.ctx.files;
  }, [model, filter]);
  const current = model.ctx.files.find((f) => f.module === fileSel) ?? files[0];
  const units = useMemo(
    () => (current ? model.units.filter((u) => u.module === current.module).sort((a, b) => (a.line ?? 0) - (b.line ?? 0)) : []),
    [model, current],
  );
  const [hover, setHover] = useState<string | null>(null);
  if (!current) return <div className="card empty">Nenhum arquivo analisado.</div>;
  const total = current.loc || 1;
  const cycles = model.ctx.metrics.cycles.filter((c) => c.includes(current.module));

  return (
    <div className="files-layout">
      <section className="card flush">
        <div style={{ padding: "14px 14px 4px" }}>
          <div className="seg">
            <button className={filter === "mixed" ? "on" : ""} onClick={() => setFilter("mixed")}>
              misturam contextos
            </button>
            <button className={filter === "all" ? "on" : ""} onClick={() => setFilter("all")}>
              todos
            </button>
          </div>
        </div>
        <div className="file-list">
          {files.map((f) => (
            <button key={f.module} className={`file-item${f.module === current.module ? " on" : ""}`} onClick={() => onFile(f.module)}>
              <div className="row" style={{ gap: 6 }}>
                <span className="fn">{f.file}</span>
                {f.is_god && <span className="badge">god</span>}
                {f.is_layer && <Layers size={12} color="var(--muted)" />}
              </div>
              <Stack composition={f.composition} model={model} />
              <span className="meta">
                {fmt(f.loc)} linhas · {f.contexts} contexto(s) · coesão {pct(f.cohesion)}
              </span>
            </button>
          ))}
        </div>
      </section>
      <section className="col" style={{ gap: 18, minWidth: 0 }}>
        <div className="card">
          <div className="row">
            <div>
              <h3 style={{ fontSize: 16 }}>{current.file}</h3>
              <div className="meta">
                {fmt(current.loc)} linhas · {current.functions} funções · {current.entrypoints} entrypoints · complexidade {current.complexity}
                {current.churn?.commits ? ` · ${current.churn.commits} commits em 12 meses` : ""}
              </div>
            </div>
            <span className="spacer" style={{ flex: 1 }} />
            {current.is_god && <span className="badge">god file</span>}
            {current.is_layer && <span className="badge soft">módulo de camada</span>}
          </div>
          <div className="row" style={{ marginTop: 18, justifyContent: "space-between" }}>
            <b style={{ fontSize: 12 }}>Faixa de contextos por linha</b>
            <span className="meta">coesão {pct(current.cohesion)}</span>
          </div>
          <div className="stripe" style={{ marginTop: 8 }}>
            {units.map((u) => (
              <div
                key={u.id}
                title={`${u.name} · ${model.label(u.context)} · linhas ${u.line}–${u.end_line}`}
                onMouseEnter={() => setHover(u.id)}
                onMouseLeave={() => setHover(null)}
                onClick={() => onNode(u.id)}
                style={{
                  left: `${(((u.line ?? 1) - 1) / total) * 100}%`,
                  width: `${Math.max(((u.loc ?? 1) / total) * 100, 0.25)}%`,
                  background: model.color(u.context),
                  opacity: hover && hover !== u.id ? 0.45 : 1,
                }}
              />
            ))}
          </div>
          <div className="ruler">
            <span>1</span>
            <span>{Math.round(total / 4)}</span>
            <span>{Math.round(total / 2)}</span>
            <span>{Math.round((total * 3) / 4)}</span>
            <span>{total}</span>
          </div>
          <div className="chips" style={{ justifyContent: "flex-start" }}>
            {Object.entries(current.composition).map(([ctx, v]) => (
              <span key={ctx} className="chip">
                <span className="dot" style={{ background: model.color(ctx) }} />
                {model.label(ctx)} · {v}
              </span>
            ))}
          </div>
          {cycles.length > 0 && (
            <div className="warn" style={{ marginTop: 14 }}>
              <AlertTriangle size={15} /> Participa de ciclo de import: {cycles[0].join(" → ")}
            </div>
          )}
        </div>
        <div className="card flush">
          <table className="tbl">
            <thead>
              <tr>
                <th>Unidade</th>
                <th>Tipo</th>
                <th>Contexto</th>
                <th className="num">Linhas</th>
                <th className="num">Compl.</th>
                <th>Plano</th>
              </tr>
            </thead>
            <tbody>
              {units.map((u) => (
                <tr key={u.id} onMouseEnter={() => setHover(u.id)} onMouseLeave={() => setHover(null)} style={{ cursor: "pointer" }} onClick={() => onNode(u.id)}>
                  <td>
                    <b style={{ fontWeight: 500 }}>{u.name}</b>
                    {u.doc && <div className="meta">{u.doc.slice(0, 90)}</div>}
                  </td>
                  <td className="muted">{u.entrypoint?.kind ?? u.kind}</td>
                  <td className="nowrap">
                    <span className="row" style={{ gap: 6 }}>
                      <span style={{ width: 8, height: 8, borderRadius: "50%", background: model.color(u.context), display: "inline-block" }} />
                      {model.label(u.context)}
                    </span>
                  </td>
                  <td className="num muted">
                    {u.line}–{u.end_line}
                  </td>
                  <td className="num muted">{u.kind === "variable" ? "" : u.complexity}</td>
                  <td className="mono" style={{ color: "var(--primary)" }}>
                    {model.moveOf.get(u.id) ?? ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
