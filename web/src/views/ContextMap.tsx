import { hierarchy, pack, type HierarchyCircularNode } from "d3-hierarchy";
import { ChevronRight, Minimize2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { fmt, type Model, tint } from "../lib/model";
import { useSize } from "../lib/useSize";

interface PackDatum {
  id: string;
  name: string;
  type: "root" | "domain" | "context" | "module" | "unit";
  ctx?: string;
  value?: number;
  nodeId?: string;
  children?: PackDatum[];
}

type PNode = HierarchyCircularNode<PackDatum>;

function buildTree(model: Model): PackDatum {
  const byCtxModule = new Map<string, Map<string, PackDatum[]>>();
  for (const u of model.units) {
    if (!u.context || !u.module) continue;
    const mods = byCtxModule.get(u.context) ?? new Map<string, PackDatum[]>();
    const list = mods.get(u.module) ?? [];
    list.push({ id: u.id, name: u.name, type: "unit", ctx: u.context, value: Math.max(u.loc ?? 1, 2), nodeId: u.id });
    mods.set(u.module, list);
    byCtxModule.set(u.context, mods);
  }
  const contextDatum = (ctxId: string): PackDatum => {
    const mods = byCtxModule.get(ctxId) ?? new Map();
    return {
      id: `ctx:${ctxId}`,
      name: model.contexts.get(ctxId)?.label ?? ctxId,
      type: "context",
      ctx: ctxId,
      children: [...mods.entries()].map(([mod, units]) => ({ id: `mod:${ctxId}:${mod}`, name: mod, type: "module" as const, ctx: ctxId, children: units })),
    };
  };
  return {
    id: "root",
    name: model.graph.meta.root,
    type: "root",
    children: model.ctx.domains.map((d) =>
      d.contexts.length > 1
        ? { id: `dom:${d.id}`, name: d.label, type: "domain" as const, ctx: d.contexts[0], children: d.contexts.map(contextDatum) }
        : contextDatum(d.contexts[0]),
    ),
  };
}

interface Props {
  model: Model;
  ctxSel?: string;
  onContext: (id: string) => void;
  onNode: (id: string) => void;
}

export function ContextMap({ model, ctxSel, onContext, onNode }: Props) {
  const [ref, size] = useSize<HTMLDivElement>();
  const [focusId, setFocusId] = useState("root");
  const [showLinks, setShowLinks] = useState(true);
  const [hover, setHover] = useState<{ node: PNode; x: number; y: number } | null>(null);

  const S = 1000;
  const root = useMemo(() => {
    const h = hierarchy(buildTree(model))
      .sum((d) => d.value ?? 0)
      .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
    return pack<PackDatum>().size([S, S]).padding((d) => (d.depth === 0 ? 24 : d.data.type === "domain" ? 26 : d.data.type === "context" ? 8 : 3))(h);
  }, [model]);

  const byId = useMemo(() => new Map(root.descendants().map((d) => [d.data.id, d])), [root]);
  const ctxNodes = useMemo(() => new Map(root.descendants().filter((d) => d.data.type === "context").map((d) => [d.data.ctx!, d])), [root]);

  useEffect(() => {
    if (ctxSel && ctxNodes.has(ctxSel)) setFocusId(`ctx:${ctxSel}`);
  }, [ctxSel, ctxNodes]);

  const focus = byId.get(focusId) ?? root;
  const k = (Math.min(size.width, size.height) / (focus.r * 2)) * 0.94;
  const tx = size.width / 2 - focus.x * k;
  const ty = size.height / 2 - focus.y * k;
  const LEVEL = { root: 0, domain: 1, context: 2, module: 3, unit: 4 } as const;
  const maxLevel = Math.max(3, LEVEL[focus.data.type] + 2);

  const links = useMemo(() => {
    const maxW = Math.max(1, ...model.ctx.coupling.map((c) => c.weight));
    return model.ctx.coupling
      .filter((c) => ctxNodes.has(c.source) && ctxNodes.has(c.target))
      .map((c) => ({ ...c, a: ctxNodes.get(c.source)!, b: ctxNodes.get(c.target)!, w: 0.8 + (c.weight / maxW) * 7 }));
  }, [model, ctxNodes]);

  const path = focus.ancestors().reverse();
  const nodes = root.descendants().filter((d) => d.depth > 0 && LEVEL[d.data.type] <= maxLevel && (d === focus || d.ancestors().includes(focus) || focus === root));

  const labelFor = (d: PNode) => {
    if (d.data.type === "module") return d.data.name.split(".").slice(-2).join(".");
    return d.data.name;
  };
  const showLabel = (d: PNode) => {
    if (d.r * k < 26) return false;
    if (d.parent === focus) return true;
    if (d === focus) return false;
    return d.data.type === "context" && focus.depth === 0;
  };

  return (
    <section className="card view-card">
      <div className="toolbar">
        <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
          {path.map((p, i) => (
            <span key={p.data.id} className="row" style={{ gap: 4 }}>
              {i > 0 && <ChevronRight size={14} color="var(--muted)" />}
              <button className={`chip btn${p === focus ? " on" : ""}`} onClick={() => setFocusId(p.data.id)}>
                {p.data.type !== "root" && <span className="dot" style={{ background: model.color(p.data.ctx) }} />}
                {p.data.type === "root" ? "todos os domínios" : labelFor(p)}
              </button>
            </span>
          ))}
        </div>
        <span className="spacer" />
        <div className="seg">
          <button className={showLinks ? "on" : ""} onClick={() => setShowLinks(true)}>
            com acoplamentos
          </button>
          <button className={!showLinks ? "on" : ""} onClick={() => setShowLinks(false)}>
            só círculos
          </button>
        </div>
        {focus !== root && (
          <button className="round-btn" style={{ width: 34, height: 34 }} onClick={() => setFocusId(focus.parent?.data.id ?? "root")} title="Voltar um nível">
            <Minimize2 size={15} />
          </button>
        )}
      </div>
      <div className="canvas" ref={ref} onMouseLeave={() => setHover(null)}>
        <svg viewBox={`0 0 ${size.width} ${size.height}`} onClick={() => setFocusId(focus.parent?.data.id ?? "root")}>
          <defs>
            <filter id="soft" x="-20%" y="-20%" width="140%" height="140%">
              <feDropShadow dx="0" dy="6" stdDeviation="10" floodColor="#3c4678" floodOpacity="0.10" />
            </filter>
          </defs>
          <g style={{ transform: `translate(${tx}px, ${ty}px) scale(${k})`, transition: "transform 650ms cubic-bezier(.2,.8,.2,1)" }}>
            {nodes.map((d) => {
              const color = model.color(d.data.ctx);
              const t = d.data.type;
              const fill = t === "domain" ? "rgba(255,255,255,.55)" : t === "context" ? "#fff" : t === "module" ? tint(color, 0.16) : tint(color, 0.85);
              const stroke = t === "domain" ? "rgba(140,150,220,.35)" : t === "context" ? tint(color, 0.45) : t === "module" ? tint(color, 0.3) : "#fff";
              const selected = t === "context" && d.data.ctx === ctxSel;
              return (
                <circle
                  key={d.data.id}
                  cx={d.x}
                  cy={d.y}
                  r={d.r}
                  fill={fill}
                  stroke={selected ? color : stroke}
                  strokeWidth={(selected ? 3 : t === "unit" ? 1 : 1.5) / k}
                  strokeDasharray={t === "domain" ? `${6 / k} ${5 / k}` : undefined}
                  filter={t === "context" ? "url(#soft)" : undefined}
                  style={{ cursor: "pointer", transition: "fill .2s" }}
                  onMouseMove={(e) => {
                    const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                    setHover({ node: d, x: e.clientX - box.left, y: e.clientY - box.top });
                  }}
                  onMouseLeave={() => setHover(null)}
                  onClick={(e) => {
                    e.stopPropagation();
                    if (t === "unit" && d.data.nodeId) {
                      onNode(d.data.nodeId);
                      return;
                    }
                    if (t === "context" && d.data.ctx) onContext(d.data.ctx);
                    setFocusId(d === focus ? d.parent?.data.id ?? "root" : d.data.id);
                  }}
                />
              );
            })}
            {showLinks && focus.depth <= 1 &&
              links.map((l) => {
                const mx = (l.a.x + l.b.x) / 2;
                const my = (l.a.y + l.b.y) / 2;
                const dx = l.b.x - l.a.x;
                const dy = l.b.y - l.a.y;
                const cx = mx - dy * 0.18;
                const cy = my + dx * 0.18;
                const active = ctxSel && (l.source === ctxSel || l.target === ctxSel);
                return (
                  <path
                    key={`${l.source}-${l.target}`}
                    d={`M${l.a.x},${l.a.y} Q${cx},${cy} ${l.b.x},${l.b.y}`}
                    fill="none"
                    stroke={active ? model.color(ctxSel) : "#8C93C8"}
                    strokeOpacity={ctxSel ? (active ? 0.85 : 0.08) : 0.32}
                    strokeWidth={l.w / k}
                    strokeLinecap="round"
                    pointerEvents="none"
                  />
                );
              })}
            {nodes.filter(showLabel).map((d) => {
              const fs = Math.min(15, Math.max(10, d.r * k * 0.16)) / k;
              const t = d.data.type;
              if (t === "domain") {
                const ar = d.r - fs * 1.1;
                return (
                  <g key={`t-${d.data.id}`} pointerEvents="none">
                    <path id={`arc-${d.data.id}`} d={`M${d.x - ar},${d.y} A${ar},${ar} 0 0 1 ${d.x + ar},${d.y}`} fill="none" />
                    <text fontSize={fs * 1.05} fontWeight={600} fill="#7C8197" letterSpacing={fs * 0.12}>
                      <textPath href={`#arc-${d.data.id}`} startOffset="50%" textAnchor="middle">
                        {d.data.name.toUpperCase()}
                      </textPath>
                    </text>
                  </g>
                );
              }
              const y = t === "context" ? d.y - d.r + fs * 1.9 : d.y;
              return (
                <text
                  key={`t-${d.data.id}`}
                  x={d.x}
                  y={y}
                  textAnchor="middle"
                  dominantBaseline="middle"
                  fontSize={fs}
                  fontWeight={t === "unit" ? 500 : 600}
                  fill={t === "unit" ? "#fff" : "var(--ink)"}
                  pointerEvents="none"
                  style={{ paintOrder: "stroke", stroke: t === "unit" ? "none" : "rgba(255,255,255,.85)", strokeWidth: 3 / k }}
                >
                  {labelFor(d).length > 28 ? labelFor(d).slice(0, 26) + "…" : labelFor(d)}
                </text>
              );
            })}
          </g>
        </svg>
        {hover && (
          <div className="tooltip" style={{ left: Math.min(hover.x + 14, size.width - 280), top: hover.y + 14 }}>
            <div className="t">{hover.node.data.type === "context" ? model.label(hover.node.data.ctx) : labelFor(hover.node)}</div>
            <div className="s">
              {hover.node.data.type === "unit" ? model.nodes.get(hover.node.data.nodeId!)?.kind : hover.node.data.type} ·{" "}
              {fmt(hover.node.value ?? 0)} linhas
              {hover.node.data.type === "unit" && ` · ${model.nodes.get(hover.node.data.nodeId!)?.file}`}
            </div>
          </div>
        )}
        <div className="legend">
          {model.ctx.contexts.map((c) => (
            <button key={c.id} className={`chip btn${ctxSel === c.id ? " on" : ""}`} onClick={() => onContext(c.id)}>
              <span className="dot" style={{ background: model.color(c.id) }} />
              {c.label}
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
