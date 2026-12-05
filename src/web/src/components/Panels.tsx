import { useEffect, useState } from "react";
import { AskResult, getJSON, SUBSTRATE_LABEL } from "../api";
import type { SourceRef } from "./SourceViewer";
import { SelectionViz } from "./Viz";
import SourceViewer from "./SourceViewer";

const CONF_STYLE: Record<string, string> = {
  high: "bg-emerald-100 text-emerald-800 border-emerald-300",
  medium: "bg-amber-100 text-amber-800 border-amber-300",
  low: "bg-red-100 text-red-800 border-red-300",
};
const OUTCOME_LABEL: Record<string, string> = { answer: "Answer", no_answer: "Not in the documents", clarify: "Needs clarification", error: "Error" };

export function AnswerCard({ r, onOpen, onAsk }: { r: AskResult; onOpen: (s: SourceRef) => void; onAsk: (q: string) => void }) {
  const [flagged, setFlagged] = useState(false);
  const flag = async () => {
    await fetch("/api/feedback", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question: r.question, answer: r.text, verdict: "wrong" }),
    });
    setFlagged(true);
  };
  return (
    <div className="bg-white rounded-lg border border-zinc-200 shadow-sm p-4 flex flex-col gap-3">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-[11px] uppercase tracking-wide px-2 py-0.5 rounded bg-zinc-800 text-white">{OUTCOME_LABEL[r.outcome] ?? r.outcome}</span>
        <span className={`text-[11px] px-2 py-0.5 rounded border ${CONF_STYLE[r.confidence]}`}>
          {r.lang.toUpperCase()} · confidence {r.confidence_label}
        </span>
        <span className="text-[11px] text-zinc-500">⏱ {r.timings?.t_total?.toFixed(1)} s</span>
        {r.verify?.template && <span className="text-[11px] px-2 py-0.5 rounded bg-emerald-700 text-white">no LLM: template from the registry</span>}
        {r.verify?.deferred && <span className="text-[11px] px-2 py-0.5 rounded bg-zinc-600 text-white">deferred, needs connection</span>}
        {r.verify?.fallback && !r.verify?.deferred && <span className="text-[11px] px-2 py-0.5 rounded bg-red-600 text-white">LLM offline: verified facts shown verbatim</span>}
        <span className="flex-1" />
        <button onClick={flag} disabled={flagged} className="text-[11px] text-zinc-500 underline disabled:no-underline">
          {flagged ? "flagged for review" : "flag answer"}
        </button>
      </div>
      <p className="text-[15px] leading-relaxed text-zinc-900 whitespace-pre-wrap">{r.answer}</p>
      {r.follow_up_question && (
        <button className="self-start text-sm px-3 py-1 rounded-full border border-amber-400 bg-amber-50 hover:bg-amber-100" onClick={() => onAsk(r.question + " " + r.follow_up_question)}>
          ↳ {r.follow_up_question}
        </button>
      )}
      {r.citations.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {r.citations.map((c, i) => (
            <button
              key={i}
              onClick={() => c.page && onOpen({ doc_id: c.doc_id, page: c.page, quote: c.quote, label: c.citation })}
              className="text-xs px-2 py-1 rounded border border-zinc-300 bg-zinc-50 hover:bg-amber-50 hover:border-amber-400 text-left"
            >
              📄 {c.citation}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const ST_STYLE: Record<string, string> = { passed: "text-emerald-700", failed: "text-red-700", "not assessed": "text-zinc-500" };
const ST_SYM: Record<string, string> = { passed: "✓", failed: "✗", "not assessed": "○" };

export function EvidenceRecord({ r }: { r: AskResult }) {
  const [open, setOpen] = useState(false);
  const e: any = (r as any).evidence_record;
  if (!e || e.error) return null;
  const download = () => {
    const blob = new Blob([JSON.stringify(e, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `evidence_record_${e.created.replace(/[^0-9]/g, "")}.json`;
    a.click();
  };
  return (
    <div className="bg-white rounded-lg border border-zinc-200">
      <button className="w-full text-left px-4 py-2 text-sm font-semibold text-zinc-700 flex gap-2" onClick={() => setOpen(!open)}>
        <span>{open ? "▾" : "▸"} Evidence record</span>
        <span className="font-normal text-zinc-500 text-xs mt-0.5">
          {e.sources.length} source{e.sources.length === 1 ? "" : "s"} · {e.summary.passed} checks passed · {e.summary.failed} failed · {e.summary["not assessed"]} not assessed · {e.path} · {e.latency_s} s
        </span>
      </button>
      {open && (
        <div className="px-4 pb-4 text-xs flex flex-col gap-3">
          <div className="text-zinc-500 italic">{e.kind}</div>
          <table className="w-full">
            <thead>
              <tr className="text-left text-zinc-500">
                <th className="pr-2">Document</th>
                <th className="pr-2">Version / date</th>
                <th className="pr-2">Page</th>
                <th>Supporting text</th>
              </tr>
            </thead>
            <tbody>
              {e.sources.map((s: any, i: number) => (
                <tr key={i} className="border-t border-zinc-100 align-top">
                  <td className="pr-2 py-1">
                    {s.document}
                    {s.superseded && <span className="ml-1 text-red-700">(superseded)</span>}
                    <div className="text-zinc-400">{s.doc_type?.replace("_", " ")} · {s.assignment}</div>
                  </td>
                  <td className="pr-2">{[s.version, s.date].filter(Boolean).join(" · ") || "—"}</td>
                  <td className="pr-2">{s.page ?? "—"}</td>
                  <td className="mono text-[11px]">{s.supporting_text}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div>
            {e.checks.map((c: any, i: number) => (
              <div key={i} className={ST_STYLE[c.status]}>
                {ST_SYM[c.status]} {c.check}
                {c.why && <span className="text-zinc-400"> · {c.why}</span>}
              </div>
            ))}
          </div>
          <div className="mono text-zinc-500">
            model {e.model} · path {e.path} · {e.latency_s} s · {e.created}
          </div>
          <button onClick={download} className="self-start px-2 py-1 rounded border border-zinc-300 hover:bg-zinc-50">
            download record (JSON)
          </button>
        </div>
      )}
    </div>
  );
}

export function Trace({ r }: { r: AskResult }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="bg-white rounded-lg border border-zinc-200">
      <button className="w-full text-left px-4 py-2 text-sm font-semibold text-zinc-700 flex gap-2" onClick={() => setOpen(!open)}>
        <span>{open ? "▾" : "▸"} Trace</span>
        <span className="font-normal text-zinc-500 text-xs mt-0.5">
          route {r.route.intent} → {r.trace.facts.length} registry facts → {r.trace.evidence.length} pages → {r.route.model?.split("/").pop()} → verifier{" "}
          {r.verify.ok ? "✓" : "✗"}
          {r.verify.repairs ? " (1 repair)" : ""}
          {r.verify.claims_dropped ? ` · ${r.verify.claims_dropped} claims dropped` : ""}
        </span>
      </button>
      {open && (
        <div className="px-4 pb-4 grid md:grid-cols-2 gap-4 text-xs">
          <div>
            <div className="font-semibold mb-1">Route</div>
            <div className="mono">
              {r.route.intent} ({r.route.rule}) {r.route.missing?.length ? `missing: ${r.route.missing.join(", ")}` : ""}
            </div>
            <div className="mono text-zinc-500 break-all">{JSON.stringify(r.route.entities)}</div>
            <div className="font-semibold mt-3 mb-1">Registry facts (System 0)</div>
            {r.trace.facts.map((f) => (
              <div key={f.id} className="mb-1">
                <span className="mono text-amber-700">[{f.id}]</span> {f.text}
              </div>
            ))}
          </div>
          <div>
            <div className="font-semibold mb-1">Retrieved pages</div>
            {r.trace.evidence.map((e) => (
              <div key={e.id} className="mono">
                [{e.id}] {e.score.toFixed(3)} {e.citation}
              </div>
            ))}
            <div className="font-semibold mt-3 mb-1">Verifier</div>
            {r.verify.violations.length ? r.verify.violations.map((v, i) => <div key={i} className="text-red-700">✗ {v}</div>) : <div className="text-emerald-700">✓ every number, code and quote found in the evidence</div>}
            <div className="font-semibold mt-3 mb-1">LLM calls</div>
            {r.trace.llm_calls.map((c, i) => (
              <div key={i} className="mono">
                {c.model} {c.latency_s}s {c.cached ? "(cache)" : ""} {c.repair ? "repair" : ""}
              </div>
            ))}
            {r.trace.llm_error && <div className="text-red-700 mono break-all">{r.trace.llm_error}</div>}
            <div className="font-semibold mt-3 mb-1">Timings (s)</div>
            <div className="mono">{Object.entries(r.timings).map(([k, v]) => `${k}=${v}`).join("  ")}</div>
          </div>
        </div>
      )}
    </div>
  );
}

export function Copilot({ onOpen }: { onOpen: (s: SourceRef) => void }) {
  const [substrate, setSubstrate] = useState("concrete");
  const [mm, setMm] = useState(250);
  const [sleeve, setSleeve] = useState("");
  const [res, setRes] = useState<any>(null);
  const run = async () => {
    const q = new URLSearchParams({ substrate, buildup_mm: String(mm), ...(sleeve ? { sleeve } : {}) });
    setRes(await getJSON(`/api/registry/select?${q}`));
  };
  useEffect(() => {
    run();
  }, []);
  return (
    <div className="flex flex-col gap-4">
      <div className="bg-white rounded-lg border border-zinc-200 p-4 flex flex-wrap items-end gap-4">
        <label className="text-sm">
          Substrate
          <select className="block border rounded px-2 py-1 mt-1" value={substrate} onChange={(e) => setSubstrate(e.target.value)}>
            {["concrete", "steel", "timber", "aerated_concrete"].map((s) => (
              <option key={s} value={s}>
                {SUBSTRATE_LABEL[s]}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Build-up / clamping length (mm)
          <input type="number" className="block border rounded px-2 py-1 mt-1 w-32" value={mm} onChange={(e) => setMm(Number(e.target.value))} />
        </label>
        <label className="text-sm">
          Sleeve preference
          <select className="block border rounded px-2 py-1 mt-1" value={sleeve} onChange={(e) => setSleeve(e.target.value)}>
            <option value="">any (isotak RP default)</option>
            <option value="RP50n">RP50n / RP75n (isotak)</option>
            <option value="FI-R-20n">FI-R-20n (isoweld)</option>
          </select>
        </label>
        <button onClick={run} className="px-4 py-1.5 rounded bg-zinc-900 text-white text-sm">
          Select
        </button>
        <span className="text-xs text-zinc-500">Deterministic: values come only from the combination tables; no LLM involved.</span>
      </div>
      {res && <SelectionViz d={res.viz_data} onOpen={onOpen} />}
    </div>
  );
}

const pct = (m: any) => (m?.rate == null ? "n/a" : `${Math.round(m.rate * 100)}% (${m.k}/${m.n}, CI ${Math.round(m.ci95[0] * 100)}–${Math.round(m.ci95[1] * 100)}%)`);

export function EvalTab() {
  const [d, setD] = useState<any>(null);
  useEffect(() => {
    getJSON("/api/eval/latest").then(setD).catch(() => setD({}));
  }, []);
  if (!d) return <div className="text-sm text-zinc-500">loading…</div>;
  const runs = ["dev", "train", "extra", "synthetic", "test"].filter((k) => d[k]);
  return (
    <div className="flex flex-col gap-4">
      {d.ladder ? <Ladder l={d.ladder} /> : <div className="text-sm text-zinc-500">No ladder yet: uv run python -m helix_ai.eval.ladder</div>}
      {d.ladder_levels && <LevelLadder l={d.ladder_levels} />}
      {d.benchmark_final && <BenchmarkFinal b={d.benchmark_final} />}
      {runs.length === 0 && <div className="text-sm text-zinc-500">No eval run yet: uv run python -m helix_ai.eval.run_eval --split dev</div>}
      {runs.map((k) => {
        const s = d[k].summary;
        return (
          <div key={k} className="bg-white rounded-lg border border-zinc-200 p-4">
            <div className="flex items-baseline gap-3 mb-3">
              <h3 className="font-semibold">Split: {k}</h3>
              <span className="text-xs text-zinc-500 mono">{d[k].run}</span>
              <span className="text-xs text-zinc-500">n = {s.n}; tiny n, so intervals are wide</span>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
              <Metric label="Outcome accuracy" v={pct(s.outcome_accuracy)} />
              <Metric label="Fully correct (judge = 2)" v={pct(s.correct_2)} />
              <Metric label="Must-not-say violations" v={String(s.must_not_violations)} good={s.must_not_violations === 0} />
              <Metric label="Source doc / page" v={`${pct(s.src_doc_accuracy)} / ${pct(s.src_page_accuracy)}`} />
              {s.src_page_accuracy_ext && <Metric label="Source page incl. extra items" v={pct(s.src_page_accuracy_ext)} />}
              <Metric label="Answered without LLM" v={s.no_llm_share == null ? "n/a" : `${Math.round(s.no_llm_share * 100)}%`} />
              <Metric label="Correctness (0–2)" v={String(s.correctness_mean ?? "n/a")} />
              <Metric label="Must-have recall" v={String(s.must_have_recall ?? "n/a")} />
              <Metric label="Latency p50 / p95" v={`${s.latency_p50_s ?? "–"} s / ${s.latency_p95_s ?? "–"} s`} />
              <Metric label="Verifier: claims dropped / repairs" v={`${s.verifier_claims_dropped} / ${s.verifier_repairs}`} />
            </div>
            <table className="text-xs mt-4 w-full">
              <thead>
                <tr className="text-left text-zinc-500">
                  <th>ID</th>
                  <th>lang</th>
                  <th>expected</th>
                  <th>bot</th>
                  <th>ok</th>
                  <th>correct</th>
                  <th>src</th>
                  <th>t (s)</th>
                  <th>route</th>
                </tr>
              </thead>
              <tbody>
                {d[k].rows.map((r: any) => (
                  <tr key={r.id} className="border-t border-zinc-100">
                    <td className="mono">{r.id}</td>
                    <td>{r.lang}</td>
                    <td>{r.expected_outcome ?? "–"}</td>
                    <td>{r.bot_outcome}</td>
                    <td>{r.outcome_ok === undefined ? "–" : r.outcome_ok ? "✓" : "✗"}</td>
                    <td>{r.correctness ?? "–"}</td>
                    <td>{r.src_applicable ? (r.src_page_hit ? "✓ page" : r.src_doc_hit ? "doc" : "✗") : "–"}</td>
                    <td>{r.t_total?.toFixed?.(1)}</td>
                    <td className="mono">{r.route}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
      <div className="text-xs text-zinc-500">Verifier events logged: {d.verifier_events ?? 0} · prompt/config history entries: {d.history?.length ?? 0}</div>
    </div>
  );
}

// final benchmark (outputs/benchmark_final.json, eval/benchmark_final.py): sets never pooled, counts + Wilson 95 % CI
function BenchmarkFinal({ b }: { b: any }) {
  const sets = (b.sets ?? ["dev", "dbq"]).filter((k: string) => b.systems.some((x: any) => x[k]?.n));
  const cell = (m: any) =>
    m?.n ? (
      <span title={m.ci95 ? `95% CI ${Math.round(m.ci95[0] * 100)}–${Math.round(m.ci95[1] * 100)}%` : ""}>
        {m.k}/{m.n}
      </span>
    ) : (
      "–"
    );
  return (
    <div className="bg-white rounded-lg border border-zinc-200 p-4">
      <div className="flex items-baseline gap-3 mb-3">
        <h3 className="font-semibold">Final benchmark</h3>
        <span className="text-xs text-zinc-500 mono">
          {b.generated} · judge {b.judge}
        </span>
        <span className="text-xs text-zinc-500">hover a count for its 95% interval; sets are never pooled</span>
      </div>
      {sets.map((k: string) => (
        <table key={k} className="text-xs mb-4 w-full">
          <thead>
            <tr className="text-left text-zinc-500">
              <th>{k}</th>
              <th>hallucination</th>
              <th>right outcome</th>
              <th>fully correct</th>
              <th>doc / page</th>
              <th>p50 / p95 s</th>
              <th>LLM calls / q</th>
              <th>no LLM</th>
            </tr>
          </thead>
          <tbody>
            {b.systems
              .filter((x: any) => x[k]?.n)
              .map((x: any) => {
                const m = x[k];
                return (
                  <tr key={x.system} className="border-t border-zinc-100">
                    <td>{x.label}</td>
                    <td>{cell(m.halluc)}</td>
                    <td>{cell(m.outcome)}</td>
                    <td>{cell(m.correct)}</td>
                    <td>
                      {cell(m.doc)} / {cell(m.page)}
                    </td>
                    <td>{x.kind === "fresh" ? `${m.p50_s ?? "–"} / ${m.p95_s ?? "–"}` : "–"}</td>
                    <td>{m.llm_calls_per_q ?? "–"}</td>
                    <td>{cell(m.no_llm)}</td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      ))}
      {b.systems
        .filter((x: any) => x.kind === "planned")
        .map((x: any) => (
          <div key={x.system} className="text-xs text-zinc-500">
            {x.label}: planned, not measured
          </div>
        ))}
    </div>
  );
}

function Metric({ label, v, good }: { label: string; v: string; good?: boolean }) {
  return (
    <div className={`rounded border p-2 ${good ? "border-emerald-300 bg-emerald-50" : "border-zinc-200"}`}>
      <div className="text-[11px] text-zinc-500">{label}</div>
      <div className="font-semibold">{v}</div>
    </div>
  );
}

export function Session({ feed, onSelect }: { feed: { ts: number; source: string; result: AskResult }[]; onSelect: (r: AskResult) => void }) {
  return (
    <div className="flex flex-col gap-3">
      {feed.length === 0 && <div className="text-sm text-zinc-500">Waiting for questions from the glasses / phone… (POST /api/ask_multimodal)</div>}
      {feed.map((f, i) => (
        <div key={i} className="bg-white rounded-lg border border-zinc-200 p-3 flex gap-3 cursor-pointer hover:border-amber-400" onClick={() => onSelect(f.result)}>
          {f.result.image_url && <img src={f.result.image_url} className="w-28 h-28 object-cover rounded" alt="capture" />}
          <div className="flex-1 min-w-0">
            <div className="text-[11px] text-zinc-500">
              {new Date(f.ts * 1000).toLocaleTimeString()} · {f.source} · {f.result.route?.intent}
            </div>
            <div className="text-sm font-medium">{f.result.question}</div>
            <div className="text-sm text-zinc-700 mt-1">{f.result.answer}</div>
            {f.result.voice_url && <audio src={f.result.voice_url} controls className="mt-2 h-8" />}
          </div>
        </div>
      ))}
    </div>
  );
}

const CFG_LABEL: Record<string, string> = {
  fast_only: "8B only",
  main_only: "70B only",
  routed_no_templates: "routed 8B/70B",
  routed: "routed + templates (current)",
};

// capability ladder (outputs/ladder_levels.json): categorical slots 1-4 of the validated reference palette, fixed order
const LEVEL_METRICS: { key: string; label: string; color: string }[] = [
  { key: "correct", label: "fully correct", color: "#257de0" },
  { key: "halluc", label: "hallucination", color: "#f47230" },
  { key: "behaviour", label: "right outcome", color: "#00b894" },
  { key: "source", label: "right source", color: "#f2a600" },
];

// axis label in at most two lines that fit the group width (the long level names used to be cut mid-word)
function wrap2(t: string, max: number): string[] {
  const words = t.split(/\s+/);
  const lines = [""];
  for (const w of words) {
    const cur = lines[lines.length - 1];
    if (!cur || (cur + " " + w).length <= max) lines[lines.length - 1] = cur ? cur + " " + w : w;
    else if (lines.length < 2) lines.push(w);
    else {
      lines[1] = (lines[1] + " " + w).slice(0, max - 1) + "…";
      break;
    }
  }
  return lines;
}

function LevelSet({ name, s, levels, names }: { name: string; s: any; levels: string[]; names: Record<string, string> }) {
  const W = 720,
    H = 212,
    x0 = 36,
    y0 = 12,
    yb = H - 46;
  const gw = (W - x0 - 10) / Math.max(1, levels.length);
  const bw = Math.min(16, (gw - 16) / LEVEL_METRICS.length - 2);
  const y = (v: number) => yb - (yb - y0) * v;
  const lat: (number | null)[] = s.p50_s || [];
  const maxLat = Math.max(1, ...lat.map((v) => v ?? 0));
  const n: number[] = s.n || [];
  return (
    <div>
      <div className="text-sm font-medium">
        {name} <span className="text-xs text-zinc-500">n per level: {n.join(" / ") || "?"}</span>
      </div>
      <svg width={W} height={H} role="img" aria-label={`${name}: metrics per level`}>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={x0} x2={W - 10} y1={y(t)} y2={y(t)} stroke="#f4f4f5" />
            <text x={x0 - 6} y={y(t) + 3} fontSize="10" textAnchor="end" fill="#666666">
              {Math.round(t * 100)}%
            </text>
          </g>
        ))}
        <line x1={x0} x2={W - 10} y1={yb} y2={yb} stroke="#d4d4d8" />
        {levels.map((lv, i) => {
          const gx = x0 + i * gw + (gw - LEVEL_METRICS.length * (bw + 2)) / 2;
          return (
            <g key={lv}>
              {LEVEL_METRICS.map((m, j) => {
                const v = s[m.key]?.[i];
                if (v == null) return null;
                const h = Math.max(1, yb - y(v));
                return (
                  <g key={m.key}>
                    <rect x={gx + j * (bw + 2) - 1} y={y0} width={bw + 2} height={yb - y0} fill="transparent">
                      <title>{`${lv} ${names[lv] ?? ""}\n${m.label}: ${Math.round(v * 100)}%`}</title>
                    </rect>
                    <path
                      d={`M${gx + j * (bw + 2)},${yb} v${-(h - Math.min(4, h))} q0,-${Math.min(4, h)} ${Math.min(4, bw / 2)},-${Math.min(4, h)} h${bw - 2 * Math.min(4, bw / 2)} q${Math.min(4, bw / 2)},0 ${Math.min(4, bw / 2)},${Math.min(4, h)} V${yb} Z`}
                      fill={m.color}
                      pointerEvents="none"
                    />
                  </g>
                );
              })}
              <text x={x0 + i * gw + gw / 2} y={yb + 14} fontSize="10" textAnchor="middle" fill="#191919">
                {lv}
              </text>
              <text x={x0 + i * gw + gw / 2} y={yb + 26} fontSize="8" textAnchor="middle" fill="#666666">
                {wrap2(names[lv] ?? "", Math.floor(gw / 4.6)).map((ln, k) => (
                  <tspan key={k} x={x0 + i * gw + gw / 2} dy={k ? 10 : 0}>
                    {ln}
                  </tspan>
                ))}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="text-xs text-zinc-500 mt-1">Median latency per level (s)</div>
      <div className="flex flex-col gap-0.5 mt-1">
        {levels.map((lv, i) => (
          <div key={lv} className="flex items-center gap-2 text-xs" title={`${lv}: p50 ${lat[i] ?? "–"} s, p95 ${s.p95_s?.[i] ?? "–"} s`}>
            <span className="w-6">{lv}</span>
            <div className="h-3 bg-zinc-400 rounded-r" style={{ width: `${Math.max(0.5, ((lat[i] ?? 0) / maxLat) * 420)}px` }} />
            <span className="text-zinc-600">{lat[i] ?? "–"}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function LevelLadder({ l }: { l: any }) {
  const levels: string[] = l.levels || [];
  const names: Record<string, string> = l.level_names || {};
  const sets = Object.entries(l.sets || {}) as [string, any][];
  return (
    <div className="bg-white rounded-lg border border-zinc-200 p-4 flex flex-col gap-4">
      <div className="flex items-baseline gap-3">
        <h3 className="font-semibold">Capability ladder: what each component adds</h3>
        <span className="text-xs text-zinc-500">{l.note}</span>
      </div>
      <div className="flex gap-4 text-xs">
        {LEVEL_METRICS.map((m) => (
          <span key={m.key} className="flex items-center gap-1">
            <span className="inline-block w-3 h-3 rounded-sm" style={{ background: m.color }} />
            {m.label}
          </span>
        ))}
      </div>
      {sets.map(([name, s]) => (
        <LevelSet key={name} name={name} s={s} levels={levels} names={names} />
      ))}
      <details className="text-xs">
        <summary className="cursor-pointer text-zinc-500">Table view</summary>
        <table className="mt-2">
          <thead>
            <tr className="text-left text-zinc-500">
              <th className="pr-3">set</th>
              <th className="pr-3">level</th>
              {LEVEL_METRICS.map((m) => (
                <th key={m.key} className="pr-3">
                  {m.label}
                </th>
              ))}
              <th className="pr-3">p50 s</th>
              <th>n</th>
            </tr>
          </thead>
          <tbody>
            {sets.flatMap(([name, s]) =>
              levels.map((lv, i) => (
                <tr key={name + lv} className="border-t border-zinc-100">
                  <td className="pr-3">{name}</td>
                  <td className="pr-3">{lv}</td>
                  {LEVEL_METRICS.map((m) => (
                    <td key={m.key} className="pr-3">
                      {s[m.key]?.[i] == null ? "–" : `${Math.round(s[m.key][i] * 100)}%`}
                    </td>
                  ))}
                  <td className="pr-3">{s.p50_s?.[i] ?? "–"}</td>
                  <td>{s.n?.[i] ?? "–"}</td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </details>
    </div>
  );
}

function Ladder({ l }: { l: any }) {
  const vs: any[] = l.versions || [];
  const W = 760,
    H = 220,
    x0 = 40,
    y0 = 20;
  const x = (i: number) => x0 + (i * (W - x0 - 20)) / Math.max(1, vs.length - 1);
  const y = (v: number) => y0 + (H - y0 - 40) * (1 - v / 2);
  const pts = vs.map((v, i) => `${x(i)},${y(v.correctness_mean)}`).join(" ");
  const cfg: any[] = l.configs || [];
  const maxLat = Math.max(1, ...cfg.map((c) => c.latency_p95_s ?? 0));
  return (
    <div className="bg-white rounded-lg border border-zinc-200 p-4 flex flex-col gap-4">
      <div>
        <div className="flex items-baseline gap-3">
          <h3 className="font-semibold">Dev ladder: correctness per version</h3>
          <span className="text-xs text-zinc-500">{l.note}</span>
        </div>
        <svg width={W} height={H} className="mt-2">
          {[0, 0.5, 1, 1.5, 2].map((t) => (
            <g key={t}>
              <line x1={x0} x2={W - 10} y1={y(t)} y2={y(t)} stroke="#f4f4f5" />
              <text x={x0 - 6} y={y(t) + 3} fontSize="10" textAnchor="end" fill="#71717a">
                {t}
              </text>
            </g>
          ))}
          <polyline points={pts} fill="none" stroke="#f59e0b" strokeWidth={2} />
          {vs.map((v, i) => (
            <g key={v.run}>
              <circle cx={x(i)} cy={y(v.correctness_mean)} r={4} fill={i === vs.length - 1 ? "#b45309" : "#f59e0b"}>
                <title>{`${v.tag}\ncorrectness ${v.correctness_mean} · fully correct ${Math.round((v.correct_2 ?? 0) * 100)}% · p50 ${v.latency_p50_s}s`}</title>
              </circle>
              <text x={x(i)} y={y(v.correctness_mean) - 8} fontSize="9" textAnchor="middle" fill="#3f3f46">
                {v.correctness_mean}
              </text>
              <text x={x(i)} y={H - 22} fontSize="9" textAnchor="middle" fill="#52525b">
                {v.label}
              </text>
              <text x={x(i)} y={H - 10} fontSize="8" textAnchor="middle" fill="#a1a1aa">
                {Math.round((v.correct_2 ?? 0) * 20)}/20
              </text>
            </g>
          ))}
        </svg>
      </div>
      {cfg.length > 0 && (
        <div>
          <h3 className="font-semibold">Latency by configuration (cache off)</h3>
          <table className="text-xs mt-2">
            <thead>
              <tr className="text-left text-zinc-500">
                <th className="pr-3">Config</th>
                <th className="pr-3">n</th>
                <th className="pr-3">outcome</th>
                <th className="pr-3">no-LLM</th>
                <th className="pr-3">p50 ▮ / p95 ▯</th>
                <th className="pr-4 text-right whitespace-nowrap">p50 / p95 (s)</th>
                <th>run</th>
              </tr>
            </thead>
            <tbody>
              {cfg.map((c) => (
                <tr key={c.config} className="border-t border-zinc-100">
                  <td className="pr-3 py-1 font-medium">{CFG_LABEL[c.config] ?? c.config}</td>
                  <td className="pr-3">{c.n}</td>
                  <td className="pr-3">{Math.round(c.outcome_accuracy * 100)}%</td>
                  <td className="pr-3">{c.no_llm_share == null ? "–" : `${Math.round(c.no_llm_share * 100)}%`}</td>
                  <td className="pr-3">
                    <div className="relative h-4 w-[320px]">
                      <div className="absolute h-4 border border-zinc-400 rounded-sm" style={{ width: `${(c.latency_p95_s / maxLat) * 100}%` }} />
                      <div className="absolute h-4 bg-amber-500 rounded-sm" style={{ width: `${Math.max(0.5, (c.latency_p50_s / maxLat) * 100)}%` }} />
                    </div>
                  </td>
                  <td className="pr-4 text-right tabular-nums whitespace-nowrap">
                    {c.latency_p50_s} / {c.latency_p95_s}
                  </td>
                  <td className="mono text-zinc-500">
                    {c.run} · {c.splits}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const AUDIT_KIND: Record<string, string> = {
  number_collision: "Same number, different items",
  packing_unit: "Packing unit differs",
  fr_info_change: "Possibly superseded FR Info",
  numbering: "Mat.-Nr. vs Art.-Nr.",
};
const AUDIT_STYLE: Record<string, string> = {
  "possible conflict, needs review": "bg-red-50 text-red-800 border-red-200",
  "different numbering convention, needs review": "bg-sky-50 text-sky-800 border-sky-200",
  "possibly superseded information, needs review": "bg-amber-50 text-amber-800 border-amber-200",
};

export function Auditor() {
  const [d, setD] = useState<any>(null);
  const [kind, setKind] = useState<string>("number_collision");
  const [q, setQ] = useState("");
  const [refs, setRefs] = useState<SourceRef[]>([]);
  const [active, setActive] = useState(0);
  useEffect(() => {
    getJSON("/api/auditor").then(setD).catch(() => setD({ findings: [], counts: {} }));
  }, []);
  if (!d) return <div className="text-sm text-zinc-500">loading…</div>;
  const shown = d.findings.filter((f: any) => f.kind === kind && (!q || JSON.stringify(f).toLowerCase().includes(q.toLowerCase())));
  const openAll = (f: any, i: number) => {
    setRefs(f.evidence.filter((e: any) => e.doc_id && e.page).map((e: any) => ({ doc_id: e.doc_id, page: e.page, quote: String(e.value).split(" ")[0], label: `${e.doc_title} p.${e.page} · ${e.label}` })));
    setActive(i);
  };
  return (
    <div className="grid lg:grid-cols-2 gap-4">
      <div className="flex flex-col gap-3">
        <div className="bg-white rounded-lg border border-zinc-200 p-4">
          <h3 className="font-semibold">Knowledge auditor</h3>
          <p className="text-xs text-zinc-600 mt-1">{d.note}</p>
          <div className="flex flex-wrap gap-2 mt-3">
            {Object.keys(AUDIT_KIND).map((k) => (
              <button key={k} onClick={() => setKind(k)} className={`text-xs px-2 py-1 rounded border ${kind === k ? "bg-zinc-900 text-white border-zinc-900" : "border-zinc-300 hover:bg-zinc-50"}`}>
                {AUDIT_KIND[k]} ({d.counts?.[k] ?? 0})
              </button>
            ))}
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="filter (item, number, document)…" className="text-xs border rounded px-2 py-1 flex-1 min-w-[160px]" />
          </div>
        </div>
        <div className="flex flex-col gap-2 max-h-[70vh] overflow-y-auto pr-1">
          {shown.length === 0 && <div className="text-sm text-zinc-500">No findings of this kind.</div>}
          {shown.slice(0, 200).map((f: any) => (
            <div key={f.id} className="bg-white rounded-lg border border-zinc-200 p-3">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="mono text-[11px] text-zinc-400">{f.id}</span>
                <span className={`text-[11px] px-2 py-0.5 rounded border ${AUDIT_STYLE[f.label] ?? "border-zinc-200"}`}>{f.label}</span>
                <span className="text-[11px] text-zinc-400">{f.resolution}</span>
              </div>
              <div className="text-sm mt-1">{f.summary}</div>
              <div className="flex flex-wrap gap-1 mt-2">
                {f.evidence.map((e: any, i: number) => (
                  <button
                    key={i}
                    disabled={!e.doc_id}
                    onClick={() => openAll(f, f.evidence.filter((x: any) => x.doc_id && x.page).indexOf(e))}
                    className="text-[11px] px-2 py-0.5 rounded border border-zinc-300 bg-zinc-50 hover:bg-amber-50 text-left"
                  >
                    📄 {e.doc_title ?? "?"} p.{e.page ?? "–"} · {e.label}: <span className="mono font-medium">{String(e.value)}</span>
                  </button>
                ))}
              </div>
            </div>
          ))}
          {shown.length > 200 && <div className="text-xs text-zinc-500">showing 200 of {shown.length}; use the filter</div>}
        </div>
      </div>
      <div className="bg-white rounded-lg border border-zinc-200 shadow-sm h-[78vh] sticky top-4 overflow-hidden">
        <SourceViewer refs={refs} active={active} setActive={setActive} />
      </div>
    </div>
  );
}
