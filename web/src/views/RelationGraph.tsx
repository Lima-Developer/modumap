import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type SimulationLinkDatum, type SimulationNodeDatum } from "d3-force";
import { select } from "d3-selection";
import { zoom, zoomIdentity, type ZoomBehavior, type ZoomTransform } from "d3-zoom";
import { FileCode2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { type Model, tint } from "../lib/model";
import type { GNode } from "../lib/types";
import { useSize } from "../lib/useSize";

interface SimNode extends SimulationNodeDatum {
  id: string;
  node: GNode;
  r: number;
  ctx: string;
}
interface SimLink extends SimulationLinkDatum<SimNode> {
  weight: number;
  types: Set<string>;
  cross: boolean;
}

const EDGE_FILTERS: { id: string; label: string; types: string[] | null }[] = [
  { id: "all", label: "todas", types: null },
  { id: "calls", label: "chamadas", types: ["calls"] },
  { id: "types", label: "tipos e herança", types: ["uses_type", "inherits", "references"] },
  { id: "globals", label: "estado global", types: ["reads_global", "decorated_by"] },
];

interface Props {
  model: Model;
  ctxSel?: string;
  nodeSel?: string;
  onNode: (id?: string) => void;
  onContext: (id?: string) => void;
  onFile: (module: string) => void;
}

export function RelationGraph({ model, ctxSel, nodeSel, onNode, onContext, onFile }: Props) {
  const [ref, size] = useSize<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const zoomRef = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const [transform, setTransform] = useState<ZoomTransform>(zoomIdentity);
  const [edgeFilter, setEdgeFilter] = useState("all");
  const [crossOnly, setCrossOnly] = useState(false);
  const [hover, setHover] = useState<string | null>(null);

  const layout = useMemo(() => {
    const ctxIds = model.ctx.contexts.map((c) => c.id);
    const W = 1400;
    const H = 1000;
    const centers = new Map(
      ctxIds.map((id, i) => {
        const a = (i / ctxIds.length) * Math.PI * 2 - Math.PI / 2;
        return [id, { x: W / 2 + Math.cos(a) * W * 0.38, y: H / 2 + Math.sin(a) * H * 0.38 }];
      }),
    );
    let seed = 42;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const nodes: SimNode[] = model.units.map((u) => {
      const c = centers.get(u.context ?? "") ?? { x: W / 2, y: H / 2 };
      return { id: u.id, node: u, ctx: u.context ?? "", r: Math.min(16, 3.5 + Math.sqrt(u.loc ?? 1) * 0.7), x: c.x + (rnd() - 0.5) * 60, y: c.y + (rnd() - 0.5) * 60 };
    });
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const links: SimLink[] = model.unitEdges
      .filter((e) => byId.has(e.source) && byId.has(e.target))
      .map((e) => ({ source: e.source, target: e.target, weight: e.weight, types: e.types, cross: byId.get(e.source)!.ctx !== byId.get(e.target)!.ctx }));
    const sim = forceSimulation<SimNode>(nodes)
      .force("link", forceLink<SimNode, SimLink>(links).id((d) => d.id).strength((l) => (l.cross ? 0.005 : 0.25)).distance(28))
      .force("charge", forceManyBody<SimNode>().strength(-38))
      .force("collide", forceCollide<SimNode>().radius((d) => d.r + 2.5))
      .force("x", forceX<SimNode>((d) => centers.get(d.ctx)?.x ?? W / 2).strength(0.2))
      .force("y", forceY<SimNode>((d) => centers.get(d.ctx)?.y ?? H / 2).strength(0.2))
      .stop();
    for (let i = 0; i < 320; i++) sim.tick();
    const hulls = ctxIds.map((id) => {
      const members = nodes.filter((n) => n.ctx === id);
      if (!members.length) return null;
      const cx = members.reduce((s, n) => s + n.x!, 0) / members.length;
      const cy = members.reduce((s, n) => s + n.y!, 0) / members.length;
      const dists = members.map((n) => Math.hypot(n.x! - cx, n.y! - cy) + n.r).sort((a, b) => a - b);
      const r = dists[Math.min(dists.length - 1, Math.floor(dists.length * 0.9))] + 14;
      return { id, cx, cy, r };
    }).filter(Boolean) as { id: string; cx: number; cy: number; r: number }[];
    return { nodes, links, byId, hulls };
  }, [model]);

  // zoom + initial fit
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const z = zoom<SVGSVGElement, unknown>().scaleExtent([0.2, 8]).on("zoom", (e) => setTransform(e.transform));
    zoomRef.current = z;
    const sel = select(svg).call(z);
    const xs = layout.hulls.flatMap((h) => [h.cx - h.r, h.cx + h.r]);
    const ys = layout.hulls.flatMap((h) => [h.cy - h.r, h.cy + h.r]);
    const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
    const k = Math.min(size.width / (maxX - minX), size.height / (maxY - minY)) * 0.92;
    sel.call(z.transform, zoomIdentity.translate(size.width / 2 - ((minX + maxX) / 2) * k, size.height / 2 - ((minY + maxY) / 2) * k).scale(k));
    return () => {
      sel.on(".zoom", null);
    };
  }, [layout, size.width, size.height]);

  // center on selection
  useEffect(() => {
    const svg = svgRef.current;
    const n = nodeSel ? layout.byId.get(nodeSel) : undefined;
    if (!svg || !n || !zoomRef.current) return;
    const k = Math.max(transform.k, 1.6);
    select(svg).call(zoomRef.current.transform, zoomIdentity.translate(size.width / 2 - 150 - n.x! * k, size.height / 2 - n.y! * k).scale(k));
  }, [nodeSel, layout]);

  const allowed = EDGE_FILTERS.find((f) => f.id === edgeFilter)?.types;
  const links = layout.links.filter((l) => (!allowed || [...l.types].some((t) => allowed.includes(t))) && (!crossOnly || l.cross));
  const focusId = nodeSel ?? hover ?? undefined;
  const neighbours = useMemo(() => {
    const s = new Set<string>();
    if (!focusId) return s;
    for (const l of links) {
      const a = (l.source as SimNode).id;
      const b = (l.target as SimNode).id;
      if (a === focusId) s.add(b);
      if (b === focusId) s.add(a);
    }
    return s;
  }, [focusId, links]);
  const dimmed = (n: SimNode) => (focusId ? n.id !== focusId && !neighbours.has(n.id) : ctxSel ? n.ctx !== ctxSel : false);

  const sel = nodeSel ? model.nodes.get(nodeSel) : undefined;
  const relations = useMemo(() => {
    if (!nodeSel) return { uses: [], usedBy: [] };
    const uses = model.unitEdges.filter((e) => e.source === nodeSel).sort((a, b) => b.weight - a.weight);
    const usedBy = model.unitEdges.filter((e) => e.target === nodeSel).sort((a, b) => b.weight - a.weight);
    return { uses, usedBy };
  }, [model, nodeSel]);
  const tests = useMemo(() => {
    if (!nodeSel) return [] as string[];
    const ids = new Set([nodeSel, ...(model.children.get(nodeSel) ?? []).map((c) => c.id)]);
    const files = new Set<string>();
    for (const id of ids) for (const e of model.inEdges.get(id) ?? []) if (e.type === "tests") files.add(model.nodes.get(e.source)?.file ?? "");
    return [...files].filter(Boolean).sort();
  }, [model, nodeSel]);

  return (
    <section className="card view-card">
      <div className="toolbar">
        <div className="seg">
          {EDGE_FILTERS.map((f) => (
            <button key={f.id} className={edgeFilter === f.id ? "on" : ""} onClick={() => setEdgeFilter(f.id)}>
              {f.label}
            </button>
          ))}
        </div>
        <button className={`chip btn${crossOnly ? " on" : ""}`} onClick={() => setCrossOnly((v) => !v)}>
          só entre contextos
        </button>
        <span className="spacer" />
        <span className="meta">
          {layout.nodes.length} unidades · {links.length} relações · scroll para zoom
        </span>
      </div>
      <div className="canvas" ref={ref}>
        <svg ref={svgRef} viewBox={`0 0 ${size.width} ${size.height}`} onClick={() => onNode(undefined)}>
          <g transform={transform.toString()}>
            {layout.hulls.map((h) => {
              const color = model.color(h.id);
              const on = !ctxSel || ctxSel === h.id;
              return (
                <g key={h.id} opacity={on ? 1 : 0.35} style={{ cursor: "pointer" }} onClick={(e) => { e.stopPropagation(); onContext(ctxSel === h.id ? undefined : h.id); }}>
                  <circle cx={h.cx} cy={h.cy} r={h.r} fill={tint(color, 0.06)} stroke={tint(color, 0.35)} strokeWidth={1.2 / transform.k} strokeDasharray={`${5 / transform.k} ${4 / transform.k}`} />
                  <text x={h.cx} y={h.cy - h.r - 8 / transform.k} textAnchor="middle" fontSize={13 / Math.sqrt(transform.k)} fontWeight={600} fill={color}>
                    {model.contexts.get(h.id)?.label}
                  </text>
                </g>
              );
            })}
            {links.map((l, i) => {
              const a = l.source as SimNode;
              const b = l.target as SimNode;
              const active = focusId && (a.id === focusId || b.id === focusId);
              const faded = focusId ? !active : ctxSel ? a.ctx !== ctxSel && b.ctx !== ctxSel : false;
              return (
                <line
                  key={i}
                  x1={a.x}
                  y1={a.y}
                  x2={b.x}
                  y2={b.y}
                  stroke={active ? model.color(a.id === focusId ? b.ctx : a.ctx) : l.cross ? "#FF8A80" : "#B9BDD6"}
                  strokeOpacity={faded ? 0.05 : active ? 0.9 : l.cross ? 0.35 : 0.45}
                  strokeWidth={(active ? 1.8 : 0.8 + Math.min(l.weight, 4) * 0.25) / Math.sqrt(transform.k)}
                />
              );
            })}
            {layout.nodes.map((n) => {
              const color = model.color(n.ctx);
              const isSel = n.id === nodeSel;
              return (
                <g
                  key={n.id}
                  transform={`translate(${n.x},${n.y})`}
                  opacity={dimmed(n) ? 0.15 : 1}
                  style={{ cursor: "pointer" }}
                  onMouseEnter={() => setHover(n.id)}
                  onMouseLeave={() => setHover(null)}
                  onClick={(e) => {
                    e.stopPropagation();
                    onNode(n.id);
                  }}
                >
                  {n.node.entrypoint && <circle r={n.r + 3.5} fill="none" stroke={color} strokeWidth={1.4} strokeOpacity={0.6} />}
                  <circle r={n.r} fill={n.node.kind === "variable" ? "#fff" : color} stroke={isSel ? "var(--ink)" : n.node.kind === "variable" ? color : "#fff"} strokeWidth={isSel ? 2.5 : 1.5} />
                  {(transform.k > 1.7 || isSel || n.id === hover) && (
                    <text y={-n.r - 5} textAnchor="middle" fontSize={11 / transform.k + 2} fontWeight={500} fill="var(--ink)" style={{ paintOrder: "stroke", stroke: "#fff", strokeWidth: 3 }}>
                      {n.node.name}
                    </text>
                  )}
                </g>
              );
            })}
          </g>
        </svg>
        <div className="legend">
          <span className="chip">● função/classe</span>
          <span className="chip">○ variável de módulo</span>
          <span className="chip">◎ entrypoint</span>
          <span className="chip" style={{ color: "#E5483D" }}>— relação entre contextos</span>
        </div>
        {sel && (
          <div className="side" onClick={(e) => e.stopPropagation()}>
            <button className="close" onClick={() => onNode(undefined)}>
              <X size={16} />
            </button>
            <div className="row" style={{ gap: 8 }}>
              <span className="dot" style={{ width: 10, height: 10, borderRadius: "50%", background: model.color(sel.context) }} />
              <span className="meta">{model.label(sel.context)}</span>
            </div>
            <h4 style={{ marginTop: 8 }}>{sel.qualname ?? sel.name}</h4>
            <div className="meta">
              {sel.entrypoint ? `${sel.entrypoint.framework} ${sel.entrypoint.kind}` : sel.kind} · {sel.loc} linhas · complexidade {sel.complexity ?? 0}
            </div>
            {sel.entrypoint?.arg && <div className="mono" style={{ marginTop: 6 }}>{sel.entrypoint.arg}</div>}
            {sel.doc && <p style={{ fontSize: 12, color: "var(--ink-2)", lineHeight: 1.5 }}>{sel.doc}</p>}
            <button className="link" style={{ marginTop: 4 }} onClick={() => onFile(sel.module!)}>
              <FileCode2 size={13} /> {sel.file}:{sel.line}
            </button>
            {model.moveOf.get(sel.id) && (
              <div className="chip" style={{ marginTop: 10, background: "var(--primary-soft)", color: "var(--primary)" }}>
                plano → {model.moveOf.get(sel.id)}
              </div>
            )}
            <div className="grp">USA ({relations.uses.length})</div>
            {relations.uses.map((e) => {
              const t = model.nodes.get(e.target)!;
              return (
                <div key={e.target} className="rel" onClick={() => onNode(e.target)}>
                  <span className="dot" style={{ background: model.color(t.context) }} />
                  {t.name}
                  <span className="type">{[...e.types].join(", ")}</span>
                </div>
              );
            })}
            <div className="grp">USADO POR ({relations.usedBy.length})</div>
            {relations.usedBy.map((e) => {
              const s = model.nodes.get(e.source)!;
              return (
                <div key={e.source} className="rel" onClick={() => onNode(e.source)}>
                  <span className="dot" style={{ background: model.color(s.context) }} />
                  {s.name}
                  <span className="type">{[...e.types].join(", ")}</span>
                </div>
              );
            })}
            {tests.length > 0 && (
              <>
                <div className="grp">TESTES ({tests.length})</div>
                {tests.map((f) => (
                  <div key={f} className="mono muted" style={{ padding: "3px 0" }}>
                    {f}
                  </div>
                ))}
              </>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
