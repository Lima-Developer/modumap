import { Check, Copy } from "lucide-react";
import { useState } from "react";
import type { Model } from "../lib/model";

export function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-label="modumap">
      <defs>
        <linearGradient id="lg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#7FB2FF" />
          <stop offset="1" stopColor="#2F80FF" />
        </linearGradient>
      </defs>
      <circle cx="13" cy="13" r="9" fill="url(#lg)" opacity="0.95" />
      <circle cx="20.5" cy="18.5" r="7.5" fill="#2F80FF" opacity="0.55" />
      <circle cx="11" cy="21.5" r="4.5" fill="#8B5CF6" opacity="0.55" />
    </svg>
  );
}

export function ScoreRing({ value, size = 200, stroke = 10, color, after }: { value: number; size?: number; stroke?: number; color: string; after?: number | null }) {
  const r = (size - stroke) / 2 - 6;
  const c = 2 * Math.PI * r;
  const ar = r - stroke - 6;
  const ac = 2 * Math.PI * ar;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--surface-2)" strokeWidth={stroke} />
      <circle
        cx={size / 2}
        cy={size / 2}
        r={r}
        fill="none"
        stroke={color}
        strokeWidth={stroke}
        strokeLinecap="round"
        strokeDasharray={`${(c * value) / 100} ${c}`}
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
        style={{ transition: "stroke-dasharray .8s ease" }}
      />
      {after != null && (
        <circle
          cx={size / 2}
          cy={size / 2}
          r={ar}
          fill="none"
          stroke="var(--primary)"
          strokeOpacity={0.35}
          strokeWidth={3}
          strokeDasharray={`${(ac * after) / 100} ${ac}`}
          strokeLinecap="round"
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      )}
      <circle cx={size / 2 + r * Math.cos(-Math.PI / 2 + (2 * Math.PI * value) / 100)} cy={size / 2 + r * Math.sin(-Math.PI / 2 + (2 * Math.PI * value) / 100)} r={stroke / 2 + 3} fill="#fff" stroke={color} strokeWidth={3} />
    </svg>
  );
}

export function Stack({ composition, model, thick, onPick }: { composition: Record<string, number>; model: Model; thick?: boolean; onPick?: (ctx: string) => void }) {
  const total = Object.values(composition).reduce((a, b) => a + b, 0) || 1;
  return (
    <div className={`stack${thick ? " thick" : ""}`}>
      {Object.entries(composition).map(([ctx, v]) => (
        <div
          key={ctx}
          title={`${model.label(ctx)} · ${v} linhas (${Math.round((v / total) * 100)}%)`}
          onClick={onPick ? () => onPick(ctx) : undefined}
          style={{ width: `${(v / total) * 100}%`, background: model.color(ctx), cursor: onPick ? "pointer" : undefined }}
        />
      ))}
    </div>
  );
}

export function Dot({ color, size = 9 }: { color: string; size?: number }) {
  return <span className="dot" style={{ background: color, width: size, height: size, borderRadius: "50%", display: "inline-block", flex: "none" }} />;
}

export function CodeBlock({ code }: { code: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };
  return (
    <pre className="code">
      <button className="copy" onClick={copy}>
        {copied ? <Check size={12} /> : <Copy size={12} />} {copied ? "copiado" : "copiar"}
      </button>
      {code}
    </pre>
  );
}

export function initials(label: string): string {
  const words = label.replace(/›/g, " ").split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[words.length - 1][0] : label.slice(0, 2)).toUpperCase();
}
