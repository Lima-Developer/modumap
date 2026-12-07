import { AlertTriangle, ArrowRight, CheckCircle2, FilePlus2, FlaskConical, Info } from "lucide-react";
import { useState } from "react";
import { CodeBlock, ScoreRing } from "../components/ui";
import { fmt, type Model, scoreColor } from "../lib/model";
import type { Step, Update } from "../lib/types";

interface Props {
  model: Model;
  onFile: (module: string) => void;
  onNode: (id: string) => void;
}

function Updates({ title, items }: { title: string; items?: Update[] }) {
  if (!items?.length) return null;
  return (
    <div className="card">
      <h3>
        {title} <span className="meta">({items.length})</span>
      </h3>
      {items.slice(0, 80).map((u, i) => (
        <div className="diff" key={i}>
          <span className="f">
            {u.file}
            {u.line ? `:${u.line}` : u.lines?.length ? ` · linhas ${u.lines.slice(0, 8).join(", ")}${u.lines.length > 8 ? "…" : ""}` : ""}
            {u.count && u.count > 1 ? ` · ${u.count}×` : ""}
          </span>
          <span className="b">{u.before}</span>
          <ArrowRight size={13} color="var(--muted)" />
          <span className="a">{Array.isArray(u.after) ? u.after.join("  |  ") : u.after}</span>
        </div>
      ))}
    </div>
  );
}

function StepDetail({ step, model, onNode }: { step: Step; model: Model; onNode: (id: string) => void }) {
  return (
    <div className="col" style={{ gap: 18 }}>
      <div className="card">
        <div className="row">
          <span className="step-n" style={{ background: "var(--primary)", color: "#fff" }}>
            {step.n}
          </span>
          <h3 style={{ margin: 0, fontSize: 15 }}>{step.title}</h3>
        </div>
        <p className="muted" style={{ lineHeight: 1.6, marginBottom: 0 }}>
          {step.description}
        </p>
        {!!step.contexts?.length && (
          <div className="chips" style={{ justifyContent: "flex-start" }}>
            {step.contexts.map((c) => (
              <span key={c} className="chip">
                <span className="dot" style={{ background: model.color(c) }} />
                {model.label(c)}
              </span>
            ))}
          </div>
        )}
        {!!step.create?.length && (
          <div className="row" style={{ marginTop: 14, flexWrap: "wrap" }}>
            <FilePlus2 size={15} color="var(--green)" />
            {step.create.map((c) => (
              <span key={c} className="chip mono">
                {c}
              </span>
            ))}
          </div>
        )}
        {step.risks?.map((r) => (
          <div key={r} className="warn" style={{ marginTop: 12 }}>
            <AlertTriangle size={15} style={{ flex: "none" }} /> {r}
          </div>
        ))}
      </div>

      {step.modules?.map((m) => (
        <div className="card" key={m.module}>
          <div className="row">
            <h3 style={{ margin: 0 }} className="mono">
              {m.file}
            </h3>
            <span className="badge soft">{m.layer}</span>
            <span className="meta" style={{ marginLeft: "auto" }}>
              {m.units.length} unidades · {fmt(m.units.reduce((s, u) => s + u.loc, 0))} linhas
            </span>
          </div>
          <table className="tbl" style={{ marginTop: 10 }}>
            <thead>
              <tr>
                <th>Unidade</th>
                <th>Tipo</th>
                <th>Origem</th>
                <th className="num">Linhas</th>
              </tr>
            </thead>
            <tbody>
              {m.units.map((u) => (
                <tr key={u.id} style={{ cursor: "pointer" }} onClick={() => onNode(u.id)}>
                  <td>
                    <b style={{ fontWeight: 500 }}>{u.name}</b>
                  </td>
                  <td className="muted">{u.entrypoint || u.kind}</td>
                  <td className="mono muted">{u.from_file}</td>
                  <td className="num muted">
                    {u.lines[0]}–{u.lines[1]}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {m.header.trim() && (
            <>
              <div className="meta" style={{ margin: "14px 0 6px" }}>
                Cabeçalho de imports sugerido
              </div>
              <CodeBlock code={m.header.trimEnd()} />
            </>
          )}
        </div>
      ))}

      {step.origin_changes?.filter((o) => o.add?.length).map((o) => (
        <div className="card" key={o.file}>
          <h3>
            Em <span className="mono">{o.file}</span>
          </h3>
          <div className="meta" style={{ marginBottom: 8 }}>
            Remova as unidades acima e adicione:
          </div>
          <CodeBlock code={o.add!.join("\n")} />
        </div>
      ))}

      <Updates title="Atualizar imports" items={step.import_updates} />
      <Updates title="Atualizar acessos por atributo" items={step.attr_updates} />
      <Updates title="Atualizar alvos de mock.patch" items={step.patch_updates} />

      {(!!step.tests?.length || !!step.validate?.length) && (
        <div className="card">
          {!!step.tests?.length && (
            <>
              <h3 className="row">
                <FlaskConical size={15} /> Testes afetados
              </h3>
              <div className="chips" style={{ justifyContent: "flex-start", marginBottom: 12 }}>
                {step.tests.map((t) => (
                  <span key={t} className="chip mono">
                    {t}
                  </span>
                ))}
              </div>
            </>
          )}
          {!!step.validate?.length && (
            <>
              <h3 className="row">
                <CheckCircle2 size={15} color="var(--green)" /> Validar
              </h3>
              <CodeBlock code={step.validate.join("\n")} />
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function PlanView({ model, onNode }: Props) {
  const plan = model.plan;
  const [n, setN] = useState(plan.steps?.[0]?.n ?? 1);
  const before = model.ctx.metrics.score;
  const after = plan.after?.score ?? before;
  if (!plan.steps?.length)
    return (
      <div className="card empty">
        <CheckCircle2 size={28} color="var(--green)" />
        <p>Nenhum arquivo precisa ser dividido agora.</p>
        {plan.observations?.map((o) => (
          <p key={o.message} className="muted">
            {o.message}
          </p>
        ))}
      </div>
    );
  const step = plan.steps.find((s) => s.n === n) ?? plan.steps[0];
  const targets = [...plan.targets].sort((a, b) => a.file.localeCompare(b.file));

  return (
    <>
      <div className="grid-2" style={{ gridTemplateColumns: "minmax(0,1fr) minmax(0,1.2fr)" }}>
        <section className="card hero" style={{ gridTemplateColumns: "auto minmax(0,1fr)" }}>
          <div className="row" style={{ gap: 0 }}>
            <div className="score-wrap" style={{ width: 120, height: 120 }}>
              <ScoreRing value={before} size={120} stroke={8} color={scoreColor(before)} />
              <div className="center">
                <div>
                  <b style={{ fontSize: 28 }}>{before}</b>
                  <span>hoje</span>
                </div>
              </div>
            </div>
            <ArrowRight size={18} color="var(--muted)" style={{ margin: "0 6px" }} />
            <div className="score-wrap" style={{ width: 120, height: 120 }}>
              <ScoreRing value={after} size={120} stroke={8} color={scoreColor(after)} />
              <div className="center">
                <div>
                  <b style={{ fontSize: 28 }}>{after}</b>
                  <span>após o plano</span>
                </div>
              </div>
            </div>
          </div>
          <div>
            <p className="title">Somente sugestão</p>
            <div className="meta" style={{ lineHeight: 1.6 }}>
              Nada é alterado no código. Estratégia <b>{plan.strategy}</b>: {plan.summary.moves} unidades ({fmt(plan.summary.moved_loc ?? 0)} linhas) de{" "}
              {plan.origins.join(", ")} para {plan.summary.new_modules} módulos novos, em {plan.summary.steps} passos.
            </div>
            {plan.kernel_module && (
              <div className="chip" style={{ marginTop: 10 }}>
                estado compartilhado → <b className="mono">{plan.kernel_module}</b>
              </div>
            )}
          </div>
        </section>
        <section className="card">
          <h3>Estrutura proposta</h3>
          <div className="tree" style={{ maxHeight: 170, overflow: "auto" }}>
            {targets.map((t) => (
              <div key={t.module} className="row" style={{ gap: 8 }}>
                <span style={{ width: 8, height: 8, borderRadius: "50%", background: model.color(t.context), display: "inline-block" }} />
                <span className={t.new ? "new" : ""}>{t.file}</span>
                <span className="muted" style={{ marginLeft: "auto" }}>
                  {t.loc} linhas
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>
      {plan.warnings.map((w) => (
        <div key={w} className="warn">
          <AlertTriangle size={15} /> {w}
        </div>
      ))}
      <div className="plan-layout">
        <section className="card flush">
          <div className="steps">
            {plan.steps.map((s) => (
              <button key={s.n} className={`step-item${s.n === step.n ? " on" : ""}`} onClick={() => setN(s.n)}>
                <span className="step-n">{s.n}</span>
                <span className="col" style={{ gap: 2, minWidth: 0 }}>
                  <span className="step-title">{s.title}</span>
                  <span className="meta">
                    {s.kind === "move" || s.kind === "kernel"
                      ? `${s.modules?.reduce((a, m) => a + m.units.length, 0) ?? 0} unidades · ${s.tests?.length ?? 0} testes · ${s.patch_updates?.length ?? 0} patches`
                      : s.kind === "prepare"
                        ? "baseline"
                        : "consolidação"}
                  </span>
                </span>
              </button>
            ))}
          </div>
          {!!plan.observations?.length && (
            <div style={{ padding: "6px 18px 18px" }}>
              <div className="menu-label muted">OBSERVAÇÕES</div>
              {plan.observations.map((o) => (
                <div key={o.message} className="row meta" style={{ alignItems: "flex-start", marginBottom: 8 }}>
                  <Info size={13} style={{ flex: "none", marginTop: 2 }} /> {o.message}
                </div>
              ))}
            </div>
          )}
        </section>
        <StepDetail step={step} model={model} onNode={onNode} />
      </div>
    </>
  );
}
