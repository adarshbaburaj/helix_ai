import { useEffect, useState } from "react";
import { getJSON } from "../api";

type Doc = { title: string; type?: string; pages?: number; total?: number };
let _docs: Doc[] | null = null;

/**
 * "Reading the documents" while a new question is answered: real SFS document titles from the registry fly past
 * with a scanning beam. Shown only when the answer takes longer than ~1 s (templates and the team memory are instant).
 * The search really spans these documents; the cards are a sample of them, the answer's sources are cited afterwards.
 */
export function DocumentTravel({ stage }: { stage?: string }) {
  const [docs, setDocs] = useState<Doc[]>(_docs ?? []);
  const [i, setI] = useState(0);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!_docs) getJSON("/api/field/docs").then((d) => (_docs = d) && setDocs(d)).catch(() => {});
    const show = setTimeout(() => setVisible(true), 900); // quick answers never show the animation
    const t = setInterval(() => setI((x) => x + 1), 1600);
    return () => {
      clearTimeout(show);
      clearInterval(t);
    };
  }, []);
  if (!visible || docs.length === 0) return null;
  const cur = docs[i % docs.length];
  const total = cur.total ?? docs.length;
  return (
    <div className="mt-3 fade-up">
      <div className="relative h-36 overflow-hidden rounded-2xl bg-black/20" style={{ perspective: 900 }}>
        {[0, 1, 2].map((k) => {
          const d = docs[(i + k) % docs.length];
          return (
            <div
              key={`${i}-${k}`}
              className="paper absolute top-3 left-1/2 -ml-24 w-48 h-30 rounded-lg bg-white text-zinc-800 shadow-2xl p-3"
              style={{ animationDelay: `${k * 0.53}s`, height: 118 }}
            >
              <div className="text-[9px] uppercase tracking-wider text-amber-600 truncate">{(d.type || "document").replace(/_/g, " ")}</div>
              <div className="text-[11px] font-semibold leading-tight line-clamp-2">{d.title}</div>
              <div className="mt-2 space-y-1">
                {[90, 75, 82, 60, 70].map((w, j) => (
                  <div key={j} className="h-1 rounded bg-zinc-200" style={{ width: `${w}%` }} />
                ))}
              </div>
              <div className="beam absolute left-1 right-1 h-3 rounded bg-amber-300/40 blur-[1px]" />
            </div>
          );
        })}
        <div className="absolute inset-y-0 left-0 w-16 bg-gradient-to-r from-[#3a3c45] to-transparent" />
        <div className="absolute inset-y-0 right-0 w-16 bg-gradient-to-l from-[#3a3c45] to-transparent" />
      </div>
      <div className="flex items-center justify-between text-[11px] text-white/60 mt-2">
        <span className="truncate">
          📄 {cur.title}
          {cur.pages ? ` · ${cur.pages} p.` : ""}
        </span>
        <span className="shrink-0 ml-3 tabular-nums">
          {stage ?? "reading"} · searching {total} SFS documents
        </span>
      </div>
    </div>
  );
}
