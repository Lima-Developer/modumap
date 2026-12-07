export interface Entrypoint {
  framework: string;
  kind: string;
  arg?: string;
  registry?: string;
  on_import?: boolean;
}

export interface GNode {
  id: string;
  kind: "module" | "class" | "function" | "method" | "variable" | "external";
  name: string;
  module?: string;
  qualname?: string;
  file?: string;
  line?: number;
  end_line?: number;
  loc?: number;
  complexity?: number;
  params?: number;
  doc?: string;
  is_test?: boolean;
  is_async?: boolean;
  is_private?: boolean;
  parent?: string;
  decorators?: string[];
  entrypoint?: Entrypoint | null;
  stdlib?: boolean;
  replicable?: boolean;
  context?: string;
  externals?: string[];
  extra?: Record<string, unknown> & {
    composition?: Record<string, number>;
    fan_in?: number;
    fan_out?: number;
    tested_by?: number;
    section_title?: string;
    is_package?: boolean;
  };
}

export interface GEdge {
  source: string;
  target: string;
  type: string;
  count: number;
  lines: number[];
  confidence: "resolved" | "inferred" | "ambiguous";
}

export interface GraphData {
  meta: {
    root: string;
    tool_version: string;
    generated_at: string;
    source_roots: string[];
    timings?: Record<string, number>;
  };
  nodes: GNode[];
  edges: GEdge[];
}

export interface Context {
  id: string;
  label: string;
  tokens: string[];
  units: string[];
  kind: "domain" | "kernel" | "pinned";
  domain: string;
  color: number;
  loc: number;
  symbols: number;
  modules: Record<string, number>;
  entrypoints: string[];
  tests: string[];
  home_module: string;
  afferent: string[];
  efferent: string[];
  instability: number;
  cohesion: number;
  files: number;
}

export interface Domain {
  id: string;
  label: string;
  contexts: string[];
}

export interface FileRec {
  module: string;
  file: string;
  loc: number;
  symbols: number;
  functions: number;
  entrypoints: number;
  complexity: number;
  context: string;
  composition: Record<string, number>;
  contexts: number;
  cohesion: number;
  is_god: boolean;
  is_layer: boolean;
  god_score: number;
  hotspot: number;
  churn: { commits?: number; lines?: number };
}

export interface Metrics {
  score: number;
  score_parts: Record<string, number>;
  alignment: number;
  god_share: number;
  cross_ratio: number;
  cycles: string[][];
  dead_code: { id: string; file: string; line: number; loc: number; only_tests: boolean }[];
  totals: {
    files: number;
    test_files: number;
    loc: number;
    symbols: number;
    functions: number;
    classes: number;
    entrypoints: number;
    contexts: number;
    has_kernel: boolean;
    god_files: number;
    edges: number;
    externals: number;
    ambiguous_edges: number;
  };
  churn_available: boolean;
}

export interface ContextsData {
  contexts: Context[];
  domains: Domain[];
  coupling: { source: string; target: string; edges: number; weight: number; types: Record<string, number> }[];
  modularity: number;
  files: FileRec[];
  metrics: Metrics;
}

export interface PlanUnit {
  id: string;
  name: string;
  kind: string;
  from_file: string;
  lines: [number, number];
  loc: number;
  entrypoint: string;
}

export interface PlanModule {
  module: string;
  file: string;
  layer: string;
  header: string;
  units: PlanUnit[];
}

export interface Update {
  file: string;
  line?: number;
  lines?: number[];
  count?: number;
  before: string;
  after: string | string[];
  is_test?: boolean;
  precise?: boolean;
}

export interface Step {
  n: number;
  kind: "prepare" | "kernel" | "move" | "cleanup";
  title: string;
  description: string;
  contexts?: string[];
  create?: string[];
  modules?: PlanModule[];
  origin_changes?: { file: string; add?: string[]; remove?: number; action?: string }[];
  import_updates?: Update[];
  attr_updates?: Update[];
  patch_updates?: Update[];
  tests?: string[];
  validate?: string[];
  risks?: string[];
  loc?: number;
}

export interface PlanTarget {
  module: string;
  file: string;
  context: string;
  layer: string;
  new: boolean;
  units: string[];
  loc: number;
  origins: string[];
}

export interface Plan {
  strategy: string;
  origins: string[];
  kernel_module?: string | null;
  targets: PlanTarget[];
  moves: { unit: string; to_module: string; to_file: string; from_file: string; lines: [number, number] }[];
  steps: Step[];
  warnings: string[];
  observations: { kind: string; message: string; file?: string }[];
  after: null | {
    score: number;
    score_parts: Record<string, number>;
    alignment: number;
    files: { module: string; file: string; loc: number; cohesion: number; contexts: number; is_god: boolean; new: boolean }[];
  };
  summary: { files_to_split: number; new_modules: number; moves: number; moved_loc?: number; steps: number };
}

export type View = "overview" | "contexts" | "graph" | "files" | "plan";
