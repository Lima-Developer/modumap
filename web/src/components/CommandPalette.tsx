import { Orbit } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { type Model, search } from "../lib/model";

export function CommandPalette({ model, onClose, onPick }: { model: Model; onClose: () => void; onPick: (kind: "node" | "context", id: string) => void }) {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const hits = useMemo(() => search(model, q, 14), [model, q]);

  useEffect(() => input.current?.focus(), []);
  useEffect(() => setSel(0), [q]);

  const choose = (i: number) => {
    const h = hits[i];
    if (h) {
      onPick(h.kind, h.id);
      onClose();
    }
  };

  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className="palette" onMouseDown={(e) => e.stopPropagation()} role="dialog" aria-label="Buscar">
        <input
          ref={input}
          value={q}
          placeholder="Buscar função, classe, arquivo ou contexto…"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") onClose();
            else if (e.key === "ArrowDown") {
              e.preventDefault();
              setSel((s) => Math.min(s + 1, hits.length - 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setSel((s) => Math.max(s - 1, 0));
            } else if (e.key === "Enter") choose(sel);
          }}
        />
        <div className="results">
          {!q && <div className="empty">Digite para buscar. ↑↓ para navegar, Enter para abrir.</div>}
          {q && !hits.length && <div className="empty">Nada encontrado para “{q}”.</div>}
          {hits.map((h, i) => {
            if (h.kind === "context") {
              const c = model.contexts.get(h.id)!;
              return (
                <button key={h.id} className={`res${i === sel ? " on" : ""}`} onMouseEnter={() => setSel(i)} onClick={() => choose(i)}>
                  <Orbit size={15} color={model.color(c.id)} />
                  <b>{model.label(c.id)}</b>
                  <span className="where">contexto · {c.files} arquivos</span>
                </button>
              );
            }
            const n = model.nodes.get(h.id)!;
            return (
              <button key={h.id} className={`res${i === sel ? " on" : ""}`} onMouseEnter={() => setSel(i)} onClick={() => choose(i)}>
                <span className="dot" style={{ background: model.color(n.context) }} />
                <span>
                  <b>{n.qualname || n.name}</b> <span className="muted">{n.entrypoint?.kind ?? n.kind}</span>
                </span>
                <span className="where">
                  {n.file}:{n.line}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
