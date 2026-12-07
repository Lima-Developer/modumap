import type { Context, ContextsData, GEdge, GNode, GraphData, Plan } from "./types";

// Kept in sync with src/modumap/palette.py
export const CONTEXT_COLORS = [
  "#2F80FF", "#FF5A4E", "#22C08A", "#8B5CF6", "#F5A524", "#14B8C4", "#EC4899", "#6366F1",
  "#84CC16", "#F97316", "#0EA5E9", "#A855F7", "#10B981", "#E11D48", "#EAB308", "#64748B",
];
export const KERNEL_COLOR = "#7C8197";
export const DEPENDENCY_EDGES = new Set(["calls", "references", "uses_type", "inherits", "reads_global", "decorated_by"]);

export interface UnitEdge {
  source: string;
  target: string;
  weight: number;
  types: Set<string>;
}

export interface Model {
  graph: GraphData;
  ctx: ContextsData;
  plan: Plan;
  nodes: Map<string, GNode>;
  contexts: Map<string, Context>;
  children: Map<string, GNode[]>;
  units: GNode[];
  unitEdges: UnitEdge[];
  outEdges: Map<string, GEdge[]>;
  inEdges: Map<string, GEdge[]>;
  moveOf: Map<string, string>;
  color: (ctxId?: string) => string;
  label: (ctxId?: string, withDomain?: boolean) => string;
  unitOf: (id: string) => string;
}

export function tint(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

export function buildModel(graph: GraphData, ctx: ContextsData, plan: Plan): Model {
  const nodes = new Map(graph.nodes.map((n) => [n.id, n]));
  const contexts = new Map(ctx.contexts.map((c) => [c.id, c]));
  const domains = new Map(ctx.domains.map((d) => [d.id, d]));
  const children = new Map<string, GNode[]>();
  for (const n of graph.nodes) {
    if (!n.parent) continue;
    const list = children.get(n.parent) ?? [];
    list.push(n);
    children.set(n.parent, list);
  }
  const outEdges = new Map<string, GEdge[]>();
  const inEdges = new Map<string, GEdge[]>();
  for (const e of graph.edges) {
    (outEdges.get(e.source) ?? outEdges.set(e.source, []).get(e.source)!).push(e);
    (inEdges.get(e.target) ?? inEdges.set(e.target, []).get(e.target)!).push(e);
  }

  const unitOf = (id: string): string => {
    let n = nodes.get(id);
    while (n && n.kind === "method" && n.parent) n = nodes.get(n.parent);
    return n ? n.id : id;
  };

  const units = graph.nodes.filter(
    (n) =>
      !n.is_test &&
      (n.kind === "function" || n.kind === "class" || n.kind === "variable") &&
      nodes.get(n.parent ?? "")?.kind === "module",
  );
  const unitSet = new Set(units.map((u) => u.id));
  const agg = new Map<string, UnitEdge>();
  for (const e of graph.edges) {
    if (!DEPENDENCY_EDGES.has(e.type)) continue;
    const s = unitOf(e.source);
    const t = unitOf(e.target);
    if (s === t || !unitSet.has(s) || !unitSet.has(t)) continue;
    const key = `${s}→${t}`;
    const rec = agg.get(key) ?? { source: s, target: t, weight: 0, types: new Set<string>() };
    rec.weight += e.count;
    rec.types.add(e.type);
    agg.set(key, rec);
  }

  const color = (ctxId?: string) => {
    const c = ctxId ? contexts.get(ctxId) : undefined;
    if (!c) return "#B7B9C9";
    if (c.kind === "kernel") return KERNEL_COLOR;
    return CONTEXT_COLORS[c.color % CONTEXT_COLORS.length];
  };
  const label = (ctxId?: string, withDomain = true) => {
    const c = ctxId ? contexts.get(ctxId) : undefined;
    if (!c) return ctxId || "—";
    const d = domains.get(c.domain);
    return withDomain && d && d.contexts.length > 1 ? `${d.label} › ${c.label}` : c.label;
  };
  const moveOf = new Map(plan.moves?.map((m) => [m.unit, m.to_file]) ?? []);
  return { graph, ctx, plan, nodes, contexts, children, units, unitEdges: [...agg.values()], outEdges, inEdges, moveOf, color, label, unitOf };
}

function tokens(text: string): string[] {
  return text
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((t) => t.length > 1);
}

export interface SearchHit {
  kind: "node" | "context";
  id: string;
  score: number;
}

export function search(model: Model, query: string, limit = 12): SearchHit[] {
  const q = tokens(query);
  if (!q.length) return [];
  const hits: SearchHit[] = [];
  const scoreText = (name: string, extra: string) => {
    const nt = tokens(name);
    const et = tokens(extra);
    let s = 0;
    for (const t of q) {
      if (nt.includes(t)) s += 3;
      else if (nt.some((x) => x.startsWith(t))) s += 2;
      else if (et.some((x) => x.startsWith(t))) s += 1;
      else return 0;
    }
    return s + (name.toLowerCase() === query.toLowerCase() ? 5 : 0);
  };
  for (const c of model.ctx.contexts) {
    const s = scoreText(c.label, c.tokens.join(" "));
    if (s) hits.push({ kind: "context", id: c.id, score: s + 1 });
  }
  for (const n of model.graph.nodes) {
    if (n.is_test || n.kind === "external") continue;
    const s = scoreText(n.name, `${n.module ?? ""} ${n.doc ?? ""} ${n.entrypoint?.arg ?? ""}`);
    if (s) hits.push({ kind: "node", id: n.id, score: s - (n.kind === "method" ? 0.5 : 0) - (n.kind === "module" ? 0.2 : 0) });
  }
  return hits.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id)).slice(0, limit);
}

export const fmt = (n: number) => n.toLocaleString("pt-BR");
export const pct = (n: number) => `${Math.round(n * 100)}%`;

export function scoreColor(score: number): string {
  return score >= 80 ? "var(--green)" : score >= 60 ? "var(--amber)" : "var(--coral)";
}
