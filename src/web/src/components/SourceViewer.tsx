import { useEffect, useState } from "react";
import { getJSON, pageUrl } from "../api";

export type SourceRef = { doc_id: string; page: number; quote?: string | null; label?: string };

export default function SourceViewer({ refs, active, setActive }: { refs: SourceRef[]; active: number; setActive: (i: number) => void }) {
  const cur = refs[active];
  const [meta, setMeta] = useState<any>(null);
  const [imgErr, setImgErr] = useState(false);
  const [zoom, setZoom] = useState(false);

  useEffect(() => {
    setImgErr(false);
    setMeta(null);
    if (!cur) return;
    getJSON(`/api/source/${encodeURIComponent(cur.doc_id)}/${cur.page}`).then(setMeta).catch(() => setMeta(null));
  }, [cur?.doc_id, cur?.page]);

  if (!cur)
    return (
      <div className="h-full flex items-center justify-center text-sm text-zinc-400 p-6 text-center">
        Click a source chip or any table cell to open the original document page here.
      </div>
    );

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-zinc-200 bg-zinc-50">
        <button className="px-2 py-0.5 rounded border border-zinc-300 disabled:opacity-30" disabled={active <= 0} onClick={() => setActive(active - 1)}>
          ◀
        </button>
        <div className="flex-1 min-w-0">
          <div className="text-xs font-semibold text-zinc-800 truncate">{meta?.citation?.citation ?? cur.label ?? cur.doc_id}</div>
          <div className="text-[11px] text-zinc-500 truncate mono">{meta?.doc?.rel_path}</div>
        </div>
        <span className="text-[11px] text-zinc-500">
          {active + 1}/{refs.length}
        </span>
        <button className="px-2 py-0.5 rounded border border-zinc-300 disabled:opacity-30" disabled={active >= refs.length - 1} onClick={() => setActive(active + 1)}>
          ▶
        </button>
        <button className="px-2 py-0.5 rounded border border-zinc-300 text-xs" onClick={() => setZoom(!zoom)}>
          {zoom ? "fit" : "zoom"}
        </button>
      </div>
      <div className="flex-1 overflow-auto bg-zinc-200/60 p-2">
        {meta?.renderable && !imgErr ? (
          <img
            src={pageUrl(cur.doc_id, cur.page, cur.quote)}
            onError={() => setImgErr(true)}
            className={`mx-auto shadow bg-white ${zoom ? "max-w-none w-[160%]" : "w-full"}`}
            alt="source page"
          />
        ) : (
          <pre className="mono text-[11px] whitespace-pre-wrap bg-white p-3 rounded shadow">{meta ? <Marked text={meta.text ?? ""} q={cur.quote} /> : "loading…"}</pre>
        )}
      </div>
      {cur.quote && (
        <div className="px-3 py-1.5 text-[11px] text-zinc-600 border-t border-zinc-200 bg-amber-50">
          highlighted: <span className="mono">{cur.quote}</span>
        </div>
      )}
    </div>
  );
}

function Marked({ text, q }: { text: string; q?: string | null }) {
  if (!q || q.length < 2) return <>{text}</>;
  const parts = text.split(new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi"));
  return (
    <>
      {parts.map((p, i) => (i % 2 === 1 ? <mark key={i} className="bg-amber-300">{p}</mark> : <span key={i}>{p}</span>))}
    </>
  );
}
