import { useCallback, useEffect, useState } from "react";
import { CommandPalette } from "./components/CommandPalette";
import { Header, Menu, Rail, RightPanel } from "./components/Shell";
import { buildModel, type Model } from "./lib/model";
import type { ContextsData, GraphData, Plan, View } from "./lib/types";
import { ContextMap } from "./views/ContextMap";
import { Files } from "./views/Files";
import { Overview } from "./views/Overview";
import { PlanView } from "./views/PlanView";
import { RelationGraph } from "./views/RelationGraph";

const VIEW_IDS: View[] = ["overview", "contexts", "graph", "files", "plan"];
const TITLES: Partial<Record<View, string>> = {
  contexts: "Mapa de contextos",
  graph: "Relações entre funções e classes",
  files: "Arquivos e mistura de contextos",
  plan: "Plano de modularização",
};

async function load(): Promise<Model> {
  const get = async <T,>(name: string): Promise<T> => {
    const res = await fetch(`./data/${name}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`${name}: HTTP ${res.status}`);
    return (await res.json()) as T;
  };
  const [graph, ctx, plan] = await Promise.all([get<GraphData>("graph.json"), get<ContextsData>("contexts.json"), get<Plan>("plan.json")]);
  return buildModel(graph, ctx, plan);
}

function viewFromHash(): View {
  const v = window.location.hash.replace(/^#\/?/, "").split("?")[0] as View;
  return VIEW_IDS.includes(v) ? v : "overview";
}

export default function App() {
  const [model, setModel] = useState<Model | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setViewState] = useState<View>(viewFromHash);
  const [ctxSel, setCtxSel] = useState<string | undefined>();
  const [nodeSel, setNodeSel] = useState<string | undefined>();
  const [fileSel, setFileSel] = useState<string | undefined>();
  const [palette, setPalette] = useState(false);

  useEffect(() => {
    load().then(setModel, (e: Error) => setError(e.message));
  }, []);

  const setView = useCallback((v: View) => {
    setViewState(v);
    window.history.replaceState(null, "", `#/${v}`);
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    };
    const onHash = () => setViewState(viewFromHash());
    window.addEventListener("keydown", onKey);
    window.addEventListener("hashchange", onHash);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("hashchange", onHash);
    };
  }, []);

  const openNode = useCallback(
    (id: string) => {
      if (!model) return;
      const n = model.nodes.get(id);
      if (!n) return;
      if (n.kind === "module") {
        setFileSel(n.id);
        setView("files");
        return;
      }
      setNodeSel(model.unitOf(id));
      if (n.context) setCtxSel(n.context);
      setView("graph");
    },
    [model, setView],
  );
  const openFile = useCallback(
    (module: string) => {
      setFileSel(module);
      setView("files");
    },
    [setView],
  );

  if (error)
    return (
      <div className="loading">
        <div className="card" style={{ maxWidth: 460 }}>
          <h3>Não foi possível carregar os artefatos</h3>
          <p className="muted">{error}</p>
          <p className="muted">
            Rode <code>modumap analyze</code> e depois <code>modumap serve</code> na raiz do repositório.
          </p>
        </div>
      </div>
    );
  if (!model) return <div className="loading">carregando mapa…</div>;

  const showPanel = view === "overview" || view === "contexts";
  return (
    <div className="page">
      <div className={`frame${showPanel ? "" : " no-panel"}`}>
        <Rail model={model} view={view} onView={setView} />
        <Menu model={model} view={view} onView={setView} ctxSel={ctxSel} onContext={(id) => setCtxSel(id === ctxSel ? undefined : id)} />
        <main className="main">
          <Header model={model} title={TITLES[view]} onSearch={() => setPalette(true)} />
          {view === "overview" && (
            <Overview model={model} ctxSel={ctxSel} onContext={setCtxSel} onView={setView} onFile={openFile} onNode={openNode} />
          )}
          {view === "contexts" && <ContextMap model={model} ctxSel={ctxSel} onContext={setCtxSel} onNode={openNode} />}
          {view === "graph" && (
            <RelationGraph model={model} ctxSel={ctxSel} nodeSel={nodeSel} onNode={setNodeSel} onContext={setCtxSel} onFile={openFile} />
          )}
          {view === "files" && <Files model={model} fileSel={fileSel} onFile={setFileSel} onNode={openNode} />}
          {view === "plan" && <PlanView model={model} onFile={openFile} onNode={openNode} />}
        </main>
        {showPanel && (
          <RightPanel
            model={model}
            ctxId={ctxSel}
            onContext={setCtxSel}
            onOpen={(id) => {
              setCtxSel(id);
              setView("contexts");
            }}
          />
        )}
      </div>
      {palette && (
        <CommandPalette
          model={model}
          onClose={() => setPalette(false)}
          onPick={(kind, id) => {
            if (kind === "context") {
              setCtxSel(id);
              setView("contexts");
            } else openNode(id);
          }}
        />
      )}
    </div>
  );
}
