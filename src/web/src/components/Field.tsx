import { useEffect, useState } from "react";
import { AskResult, getJSON } from "../api";
import { AnswerCard } from "./Panels";
import { SourceRef } from "./SourceViewer";
import VizPanel from "./Viz";

type Zone = { id: string; name: string; substrate: string; membrane: string; buildup_mm: number; label: string };
type Capture = { id: number; ts: number; zone: string; image: string | null; ocr_text: string; decision: string; confirmed: any[]; codes: string[]; source: string };
type Turn = { id: number; ts: number; zone: string; lang: string; question: string; resolved_question: string; references_json: any[]; answer: string; voice: string; outcome: string; voice_url: string | null; timings: any };
type Proj = { project: { id: string; name: string; demo: boolean; note: string; active_zone: string; zones: Zone[] }; captures: Capture[]; turns: Turn[]; latency: Record<string, any> };

const STATUS_CLS: Record<string, string> = {
  documented: "border-emerald-600 text-emerald-700",
  "not documented": "border-red-600 text-red-700",
  "not assessed": "border-zinc-300 text-zinc-500",
};
const METRIC_LABEL: Record<string, string> = {
  capture_to_greeting: "capture → greeting (client)",
  speech_end_to_answer: "speech end → answer text (client)",
  speech_end_to_audio: "speech end → audio starts (client)",
  speech_end_to_answer_server: "request → answer (server)",
  speech_end_to_audio_server: "request → voice file ready (server)",
};

function RoofSchematic({ zones, active, captures, onZone }: { zones: Zone[]; active: string; captures: Capture[]; onZone: (z: string) => void }) {
  const W = 520, H = 220;
  return (
    <svg width={W} height={H + 24} role="img" aria-label="Demo roof schematic">
      {zones.map((z, i) => {
        const x = 10 + i * ((W - 20) / zones.length), w = (W - 20) / zones.length - 6;
        const caps = captures.filter((c) => c.zone === z.id);
        const on = z.id === active;
        return (
          <g key={z.id} onClick={() => onZone(z.id)} style={{ cursor: "pointer" }}>
            <rect x={x} y={10} width={w} height={H - 20} rx={6} fill={on ? "#fef3c7" : "#f4f4f5"} stroke={on ? "#b45309" : "#d4d4d8"} strokeWidth={on ? 2 : 1} />
            <text x={x + 10} y={32} fontSize="13" fontWeight={600} fill="#191919">{z.name}{on ? " (active)" : ""}</text>
            <text x={x + 10} y={50} fontSize="11" fill="#666">{z.substrate} deck · {z.membrane} membrane</text>
            <text x={x + 10} y={64} fontSize="11" fill="#666">{z.buildup_mm} mm build-up</text>
            {caps.slice(0, 6).map((c, k) => (
              <g key={c.id}>
                <circle cx={x + 40 + (k % 3) * ((w - 60) / 3)} cy={95 + Math.floor(k / 3) * 45} r={7} fill={c.confirmed.length ? "#0a7d1e" : "#a1a1aa"} />
                <text x={x + 40 + (k % 3) * ((w - 60) / 3)} y={115 + Math.floor(k / 3) * 45} fontSize="9" textAnchor="middle" fill="#3f3f46">
                  {c.confirmed[0]?.item ?? "not confirmed"}
                </text>
                <title>{`capture #${c.id} · ${new Date(c.ts * 1000).toLocaleTimeString()} · ${c.confirmed[0]?.item ?? "no registry match on the label"}`}</title>
              </g>
            ))}
          </g>
        );
      })}
      <text x={10} y={H + 16} fontSize="10" fill="#71717a">Fictional demo roof · schematic, not to scale · dots = photos (green = identity confirmed from label)</text>
    </svg>
  );
}

function Photo({ c, title }: { c?: Capture; title: string }) {
  return (
    <div className="flex-1 min-w-0">
      <div className="text-xs text-zinc-500 mb-1">{title}</div>
      {c?.image ? <img src={`/api/field/media/${c.image}`} className="rounded border border-zinc-200 max-h-56 object-contain w-full bg-zinc-50" /> : <div className="h-40 rounded border border-dashed border-zinc-300 grid place-items-center text-xs text-zinc-400">no photo</div>}
      {c && (
        <div className="text-xs mt-1">
          {c.confirmed.length ? (
            <span className="text-emerald-700">Confirmed: {c.confirmed.map((x) => `${x.item} (${x.mat_no})`).join(", ")}</span>
          ) : (
            <span className="text-zinc-500">Not confirmed{c.codes.length ? ` (family ${c.codes.join(", ")} read, item unknown)` : ""}</span>
          )}
          <span className="text-zinc-400"> · zone {c.zone} · {new Date(c.ts * 1000).toLocaleTimeString()}</span>
        </div>
      )}
    </div>
  );
}

function Assembly({ zone, onOpen }: { zone: string; onOpen: (s: SourceRef) => void }) {
  const [a, setA] = useState<any>(null);
  useEffect(() => {
    getJSON(`/api/field/assembly?zone=${zone}`).then(setA).catch(() => setA(null));
  }, [zone]);
  if (!a) return null;
  const b = a.selection?.best;
  return (
    <div className="bg-white rounded-lg border border-zinc-200 p-4">
      <h3 className="font-semibold text-sm">Assembly for {a.zone.name} (from the registry)</h3>
      {b ? (
        <div className="flex gap-4 mt-2 items-start">
          {a.image && (
            <figure className="w-56 shrink-0">
              <img src={a.image.url} className="rounded border border-zinc-200" />
              <figcaption className="text-[10px] text-zinc-500 mt-1">{a.image.caption} · {a.image.label}</figcaption>
            </figure>
          )}
          <div className="text-sm space-y-1">
            <div>Fastener <b>{b.fastener_item}</b> with sleeve <b>{b.sleeve_type}</b>, sleeve length {b.sleeve_length_mm} mm</div>
            <div>Clamping length {b.clamp_min_mm}–{b.clamp_max_mm} mm covers the {a.zone.buildup_mm} mm build-up</div>
            <button className="text-xs underline text-amber-700" onClick={() => onOpen({ doc_id: b.src_doc, page: b.src_page, quote: b.row_text, label: "combination table" })}>
              source page
            </button>
            <div className="text-xs text-zinc-500">{a.note}</div>
          </div>
        </div>
      ) : (
        <div className="text-sm text-zinc-500 mt-2">No documented combination covers this build-up.</div>
      )}
    </div>
  );
}

export default function FieldCopilot({ onOpen }: { onOpen: (s: SourceRef) => void }) {
  const [p, setP] = useState<Proj | null>(null);
  const [last, setLast] = useState<any>(null);
  const load = () => getJSON<Proj>("/api/field/project").then(setP).catch(() => {});
  useEffect(() => {
    load();
    const h = (e: Event) => {
      const m = (e as CustomEvent).detail;
      if (!m?.type?.startsWith("field")) return;
      if (m.type === "field") setLast(m);
      if (m.type === "field_voice") setLast((l: any) => (l && l.turn_id === m.turn_id ? { ...l, voice_url: m.voice_url } : l));
      load();
    };
    window.addEventListener("helix-ws", h);
    return () => window.removeEventListener("helix-ws", h);
  }, []);
  if (!p) return <div className="text-sm text-zinc-500">Loading the field project…</div>;
  const zone = p.project.active_zone;
  const setZone = (z: string) => fetch("/api/field/zone", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ zone: z }) }).then(load);
  const [cur, prev] = p.captures;
  const r: AskResult | null = last?.result ?? null;
  const comp = last?.capture?.compatibility ?? [];
  return (
    <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
      <div className="flex flex-col gap-4">
        <div className="bg-white rounded-lg border border-zinc-200 p-4">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="font-semibold">{p.project.name}</h2>
            {p.project.demo && <span className="text-xs font-semibold px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-400">DEMO PROJECT · fictional</span>}
            <a href="/field.html" target="_blank" className="ml-auto text-xs underline text-amber-700">phone page ↗</a>
            <button className="text-xs text-zinc-500 underline" onClick={() => fetch("/api/field/reset", { method: "POST" }).then(() => (setLast(null), load()))}>reset demo</button>
          </div>
          <div className="text-xs text-zinc-500 mt-1">{p.project.note}</div>
          <div className="mt-3">
            <RoofSchematic zones={p.project.zones} active={zone} captures={p.captures} onZone={setZone} />
          </div>
        </div>
        <div className="bg-white rounded-lg border border-zinc-200 p-4">
          <h3 className="font-semibold text-sm">Previous / current photo</h3>
          <div className="flex gap-3 mt-2">
            <Photo c={prev} title="previous" />
            <Photo c={cur} title="current" />
          </div>
          {comp.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2 text-xs">
              {comp.map((x: any, i: number) => (
                <span key={i} className={`px-2 py-0.5 rounded-full border ${STATUS_CLS[x.status]}`} title={x.documented_substrates?.length ? `documented substrates: ${x.documented_substrates.join(", ")}` : ""}>
                  {x.item} on {x.substrate}: {x.status}
                  {x.status === "not documented" && x.alternatives?.length ? ` (documented: ${x.alternatives.join(", ")})` : ""}
                </span>
              ))}
              {comp.map((x: any, i: number) => (
                <span key={"m" + i} className={`px-2 py-0.5 rounded-full border ${STATUS_CLS["not assessed"]}`}>{x.membrane} membrane: not assessed</span>
              ))}
            </div>
          )}
        </div>
        <Assembly zone={zone} onOpen={onOpen} />
      </div>

      <div className="flex flex-col gap-4">
        {last ? (
          <div className="bg-white rounded-lg border border-zinc-200 p-4 flex flex-col gap-2">
            <div className="text-xs text-zinc-500">
              {last.source} · {last.lang?.toUpperCase()} · zone {last.zone?.id}
            </div>
            <div className="text-sm">
              Heard: <i>“{last.transcript?.text ?? last.question}”</i>
            </div>
            {last.references?.length > 0 && (
              <div className="text-xs text-zinc-600">
                {last.references.map((x: any, i: number) => (
                  <span key={i} className="mr-2">
                    “{x.phrase}” → {x.resolved ? <b>{x.resolved}</b> : <span className="text-red-700">not confirmed: HELIX asks back</span>}
                  </span>
                ))}
              </div>
            )}
            {last.zone_context && <div className="text-xs text-zinc-600">Project context added: {last.zone_context}</div>}
            <div className="text-sm font-semibold">
              Spoken: {r?.voice}
              {last.voice_url && <audio src={last.voice_url} controls className="h-7 mt-1" />}
            </div>
          </div>
        ) : (
          <div className="bg-white rounded-lg border border-dashed border-zinc-300 p-4 text-sm text-zinc-500">
            Waiting for a question from the glasses or the phone page…
          </div>
        )}
        {r && <AnswerCard r={r} onOpen={onOpen} onAsk={() => {}} />}
        {r && r.viz && r.viz.type !== "none" && (
          <div className="bg-white rounded-lg border border-zinc-200 p-4">
            <VizPanel viz={r.viz} data={(r as any).viz_data} onOpen={onOpen} onPick={() => {}} />
          </div>
        )}
        <div className="bg-white rounded-lg border border-zinc-200 p-4">
          <h3 className="font-semibold text-sm">Latency</h3>
          <table className="text-xs mt-2">
            <thead>
              <tr className="text-left text-zinc-500">
                <th className="pr-4">metric</th><th className="pr-3">n</th><th className="pr-3">p50 ms</th><th className="pr-3">p95 ms</th><th>max ms</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(p.latency).map(([k, v]: [string, any]) => (
                <tr key={k} className="border-t border-zinc-100">
                  <td className="pr-4 py-0.5">{METRIC_LABEL[k] ?? k}</td><td className="pr-3">{v.n}</td><td className="pr-3">{v.p50_ms}</td><td className="pr-3">{v.p95_ms}</td><td>{v.max_ms}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="bg-white rounded-lg border border-zinc-200 p-4">
          <h3 className="font-semibold text-sm">Project memory: recent turns</h3>
          <ul className="text-xs mt-2 space-y-1">
            {p.turns.slice(0, 8).map((t) => (
              <li key={t.id} className="border-t border-zinc-100 pt-1">
                <span className="text-zinc-400">{new Date(t.ts * 1000).toLocaleTimeString()} · zone {t.zone} · </span>
                {t.question} → <span className="text-zinc-600">{t.voice}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
