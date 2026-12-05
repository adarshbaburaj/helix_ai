import { useEffect, useMemo, useState } from "react";
import { getJSON } from "../api";
import { ArImage } from "./ArOverlay";
import type { SourceRef } from "./SourceViewer";

type Open = (s: SourceRef) => void;

const SUBSTRATES: { id: string; label: string; fill: string }[] = [
  { id: "steel", label: "Steel deck", fill: "#9ca3af" },
  { id: "timber", label: "Timber", fill: "#b08158" },
  { id: "concrete", label: "Concrete", fill: "#a8a29e" },
  { id: "aerated_concrete", label: "Aerated concrete", fill: "#d6d3d1" },
];

const lenOf = (item?: string) => {
  const m = item?.match(/[×x](\d+(?:[.,]\d+)?)/);
  return m ? parseFloat(m[1].replace(",", ".")) : null;
};

function SrcBtn({ doc, page, quote, onOpen, children }: { doc?: string; page?: number; quote?: string; onOpen: Open; children?: React.ReactNode }) {
  if (!doc || !page) return null;
  return (
    <button
      onClick={() => onOpen({ doc_id: doc, page, quote })}
      className="text-[11px] px-2 py-0.5 rounded-full bg-white/10 hover:bg-white/20 text-white/80 border border-white/10"
      title="open the source page"
    >
      {children ?? `source p. ${page}`}
    </button>
  );
}

/** Interactive build-up explorer: substrate + build-up slider → the registry's combination table, drawn as a
 *  cross-section. Every number comes from /api/registry/select (combination tables with src_doc + src_page). */
export function BuildupExplorer({ substrate: s0 = "concrete", buildup: b0 = 200, onOpen }: { substrate?: string; buildup?: number; onOpen: Open }) {
  const [sub, setSub] = useState(s0);
  const [mm, setMm] = useState(b0);
  const [d, setD] = useState<any>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setSub(s0);
  }, [s0]);
  useEffect(() => {
    setMm(b0);
  }, [b0]);
  useEffect(() => {
    setBusy(true);
    const t = setTimeout(() => {
      getJSON(`/api/registry/select?substrate=${encodeURIComponent(sub)}&buildup_mm=${mm}`)
        .then((r) => setD(r.result?.data ?? null))
        .catch(() => setD(null))
        .finally(() => setBusy(false));
    }, 140);
    return () => clearTimeout(t);
  }, [sub, mm]);

  const best = d?.best;
  const fl = lenOf(best?.fastener_item);
  const sl = best?.sleeve_length_mm as number | undefined;
  const inside = best && mm >= best.clamp_min_mm && mm <= best.clamp_max_mm;
  const maxMm = Math.max(mm, best?.clamp_max_mm ?? 0, 120);
  const S = 150 / maxMm; // px per mm (schematic)
  const deckY = 225;
  const topY = deckY - mm * S;
  const subFill = SUBSTRATES.find((x) => x.id === sub)?.fill ?? "#9ca3af";
  const parts: Record<string, { title: string; lines: string[]; doc?: string; page?: number; quote?: string }> = best
    ? {
        sleeve: { title: `Sleeve ${best.sleeve_type}`, lines: [`length ${sl} mm`, ...(d.sleeve_items || []).map((s: any) => `${s.item}: material no. ${s.mat_no}, PU ${s.packing_unit}`)], doc: d.sleeve_items?.[0]?.src_doc, page: d.sleeve_items?.[0]?.src_page, quote: d.sleeve_items?.[0]?.row_text },
        fastener: { title: `Fastener ${best.fastener_item}`, lines: [`material no. ${best.f_matno}, PU ${best.f_pu}`], doc: best.f_doc, page: best.f_page, quote: best.f_row },
        clamp: { title: "Clamping range of this combination", lines: [`${best.clamp_min_mm}–${best.clamp_max_mm} mm`, `your build-up: ${mm} mm → ${inside ? "inside" : "outside"}`], doc: best.src_doc, page: best.src_page, quote: best.row_text },
      }
    : {};
  const hp = hover ? parts[hover] : null;

  return (
    <div className="rounded-2xl glass-soft p-4 text-white">
      <div className="flex items-center justify-between mb-3">
        <div className="text-sm font-semibold">Build-up explorer</div>
        <div className="text-[11px] text-white/50">schematic · values from the registry</div>
      </div>
      <div className="flex flex-wrap gap-1.5 mb-3">
        {SUBSTRATES.map((x) => (
          <button key={x.id} onClick={() => setSub(x.id)} className={`text-xs px-3 py-1 rounded-full border ${sub === x.id ? "bg-white text-zinc-900 border-white" : "border-white/20 text-white/80 hover:bg-white/10"}`}>
            {x.label}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-3 mb-2">
        <span className="text-xs text-white/60 w-20">build-up</span>
        <input type="range" min={40} max={400} step={5} value={mm} onChange={(e) => setMm(+e.target.value)} className="flex-1 accent-amber-400" />
        <span className="text-sm font-semibold tabular-nums w-16 text-right">{mm} mm</span>
      </div>
      <svg viewBox="0 0 560 270" className="w-full h-auto">
        <defs>
          <pattern id="ins" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="10" height="10" fill="#fcd34d" opacity=".35" />
            <line x1="0" y1="0" x2="0" y2="10" stroke="#f59e0b" strokeWidth="2" opacity=".45" />
          </pattern>
        </defs>
        {/* deck */}
        {sub === "steel" ? (
          <path d={`M20 ${deckY} ${Array.from({ length: 9 }, (_, i) => `L${40 + i * 50} ${deckY} L${55 + i * 50} ${deckY + 22} L${70 + i * 50} ${deckY + 22} L${85 + i * 50} ${deckY}`).join(" ")} L460 ${deckY}`} fill="none" stroke={subFill} strokeWidth="4" />
        ) : (
          <rect x="20" y={deckY} width="440" height="34" rx="3" fill={subFill} opacity=".9" />
        )}
        <text x="24" y={deckY + 50} fill="#fff" opacity=".6" fontSize="11">{SUBSTRATES.find((x) => x.id === sub)?.label}</text>
        {/* insulation + membrane */}
        <rect x="20" y={topY} width="440" height={deckY - topY} fill="url(#ins)" style={{ transition: "all .25s" }} />
        <rect x="20" y={topY - 5} width="440" height="5" fill="#1f2937" />
        <text x="24" y={topY - 10} fill="#fff" opacity=".7" fontSize="11">membrane</text>
        <text x="24" y={(topY + deckY) / 2} fill="#fff" opacity=".7" fontSize="11">insulation {mm} mm</text>
        {best && sl && (
          <g style={{ transition: "all .25s" }}>
            <g onMouseEnter={() => setHover("sleeve")} onMouseLeave={() => setHover(null)} className="cursor-pointer">
              <rect x="229" y={topY - 9} width="42" height="6" rx="2" fill="#e5e7eb" />
              <rect x="240" y={topY - 3} width="20" height={sl * S} rx="3" fill={hover === "sleeve" ? "#fde68a" : "#f9fafb"} opacity=".95" />
            </g>
            {fl && (
              <g onMouseEnter={() => setHover("fastener")} onMouseLeave={() => setHover(null)} className="cursor-pointer">
                <line x1="250" y1={topY - 3 + sl * S - 6} x2="250" y2={topY - 3 + sl * S - 6 + fl * S} stroke={hover === "fastener" ? "#fbbf24" : "#60a5fa"} strokeWidth="5" strokeLinecap="round" />
              </g>
            )}
          </g>
        )}
        {/* clamping range scale */}
        <g onMouseEnter={() => setHover("clamp")} onMouseLeave={() => setHover(null)} className="cursor-pointer">
          <line x1="510" y1={deckY} x2="510" y2={deckY - maxMm * S} stroke="#fff" opacity=".3" />
          {best && <rect x="502" y={deckY - best.clamp_max_mm * S} width="16" height={(best.clamp_max_mm - best.clamp_min_mm) * S} rx="4" fill={inside ? "#34d399" : "#f87171"} opacity=".85" />}
          <line x1="494" y1={topY} x2="526" y2={topY} stroke="#fbbf24" strokeWidth="2" />
          <text x="530" y={topY + 4} fill="#fbbf24" fontSize="11">{mm}</text>
          {best && <text x="472" y={deckY - best.clamp_max_mm * S + 10} fill="#fff" opacity=".7" fontSize="10">{best.clamp_max_mm}</text>}
          {best && <text x="472" y={deckY - best.clamp_min_mm * S} fill="#fff" opacity=".7" fontSize="10">{best.clamp_min_mm}</text>}
        </g>
      </svg>
      <div className="min-h-[64px] mt-1 text-sm">
        {busy && !d && <div className="text-white/50">checking the combination tables…</div>}
        {!best && d && <div className="text-white/80">No documented fastener + sleeve combination for {mm} mm on this substrate in the combination tables.</div>}
        {best && !hp && (
          <div className="flex flex-wrap items-center gap-2">
            <span className={`px-2 py-0.5 rounded-full text-xs ${inside ? "bg-emerald-400/20 text-emerald-200" : "bg-red-400/20 text-red-200"}`}>{inside ? "fits" : "outside range"}</span>
            <span>
              <b>{best.fastener_item}</b> + sleeve <b>{best.sleeve_type}</b> {sl} mm · clamping {best.clamp_min_mm}–{best.clamp_max_mm} mm
            </span>
            <SrcBtn doc={best.src_doc} page={best.src_page} quote={best.row_text} onOpen={onOpen} />
            <span className="text-white/40 text-xs">hover the sleeve, the fastener or the range bar</span>
          </div>
        )}
        {hp && (
          <div className="fade-up">
            <div className="font-semibold">{hp.title}</div>
            {hp.lines.map((l) => (
              <div key={l} className="text-white/80 text-xs">
                {l}
              </div>
            ))}
            <div className="mt-1">
              <SrcBtn doc={hp.doc} page={hp.page} quote={hp.quote} onOpen={onOpen} />
            </div>
          </div>
        )}
        {d?.alternatives?.length > 0 && (
          <div className="mt-2 text-xs text-white/60">
            Alternatives:{" "}
            {d.alternatives.slice(0, 3).map((a: any) => (
              <button key={a.fastener_item + a.sleeve_length_mm} onClick={() => onOpen({ doc_id: a.src_doc, page: a.src_page, quote: a.row_text })} className="underline decoration-dotted mr-2 hover:text-white">
                {a.fastener_item} + {a.sleeve_type} {a.sleeve_length_mm} mm ({a.clamp_min_mm}–{a.clamp_max_mm})
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

const PARAM_LABEL: Record<string, string> = {
  tool_min_W: "corded screwdriver, min.",
  battery_min_V: "battery screwdriver, min.",
  battery_min_Ah: "battery capacity, min.",
  no_impact_tool: "impact tool",
  predrill_tool: "pre-drilling tool",
};

/** Installation card: rpm per substrate as an interactive range gauge + tool requirements, each with its source. */
export function InstallCard({ code, onOpen, prefer }: { code: string; onOpen: Open; prefer?: string }) {
  const [d, setD] = useState<any>(null);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => {
    getJSON(`/api/registry/install/${encodeURIComponent(code)}`).then(setD).catch(() => setD(null));
  }, [code]);
  const rpm = useMemo(() => (d?.params || []).filter((p: any) => p.param === "rpm_range"), [d]);
  useEffect(() => {
    if (rpm.length) setSel(rpm.find((r: any) => r.substrate === prefer)?.substrate ?? rpm[0].substrate);
  }, [rpm, prefer]);
  if (!d || !(d.params || []).length) return null;
  const other = d.params.filter((p: any) => p.param !== "rpm_range");
  const parse = (v: string) => v.split(/[–-]/).map((x: string) => parseFloat(x.replace(/[^\d.]/g, "")));
  const maxRpm = Math.max(3000, ...rpm.map((r: any) => parse(r.value)[1] || 0));
  const cur = rpm.find((r: any) => r.substrate === sel);
  return (
    <div className="rounded-2xl glass-soft p-4 text-white">
      <div className="flex items-center justify-between mb-3">
        <div className="text-sm font-semibold">Setting {code}</div>
        <div className="text-[11px] text-white/50">documented substrates: {(d.substrates || []).join(", ") || "–"}</div>
      </div>
      {rpm.length > 0 && (
        <>
          <div className="flex flex-wrap gap-1.5 mb-3">
            {rpm.map((r: any) => (
              <button key={r.substrate} onClick={() => setSel(r.substrate)} className={`text-xs px-3 py-1 rounded-full border ${sel === r.substrate ? "bg-white text-zinc-900 border-white" : "border-white/20 text-white/80 hover:bg-white/10"}`}>
                {r.substrate}
              </button>
            ))}
          </div>
          <div className="relative h-10 rounded-xl bg-white/10 overflow-hidden mb-1">
            {rpm.map((r: any) => {
              const [a, b] = parse(r.value);
              return (
                <div
                  key={r.substrate}
                  onClick={() => setSel(r.substrate)}
                  className="absolute top-1 bottom-1 rounded-lg cursor-pointer"
                  style={{
                    left: `${(a / maxRpm) * 100}%`,
                    width: `${Math.max(2, ((b - a) / maxRpm) * 100)}%`,
                    background: r.substrate === sel ? "linear-gradient(90deg,#fbbf24,#f472b6)" : "rgba(255,255,255,.25)",
                    transition: "all .3s",
                  }}
                  title={`${r.substrate}: ${r.value} ${r.unit}`}
                />
              );
            })}
          </div>
          <div className="flex justify-between text-[10px] text-white/40 mb-2">
            <span>0</span>
            <span>{maxRpm} rpm</span>
          </div>
          {cur && (
            <div className="flex items-center gap-2 mb-3 fade-up" key={cur.substrate}>
              <span className="text-2xl font-semibold tabular-nums">{cur.value}</span>
              <span className="text-white/60 text-sm">{cur.unit} in {cur.substrate}</span>
              <SrcBtn doc={cur.src_doc} page={cur.src_page} quote={cur.value} onOpen={onOpen} />
            </div>
          )}
        </>
      )}
      <div className="grid grid-cols-2 gap-2">
        {other.map((p: any) => (
          <div key={p.param + p.substrate} className="rounded-xl bg-white/5 border border-white/10 p-2">
            <div className="text-[11px] text-white/50">{PARAM_LABEL[p.param] ?? p.param}</div>
            <div className="text-sm font-medium flex items-center justify-between gap-2">
              <span>{p.param === "no_impact_tool" ? (p.value === "true" ? "not allowed" : p.value) : `${p.value} ${p.unit || ""}`}</span>
              <SrcBtn doc={p.src_doc} page={p.src_page} quote={p.value} onOpen={onOpen}>
                p. {p.src_page}
              </SrcBtn>
            </div>
          </div>
        ))}
      </div>
      <div className="text-[11px] text-white/40 mt-3">Hole positions and spacing are not specified in these documents; they follow the wind-load design.</div>
    </div>
  );
}

/** Photo with the text boxes OCR read; boxes that match the registry-confirmed product are highlighted. */
export function PhotoLabel({ capture, big = false }: { capture: any; big?: boolean }) {
  const [hover, setHover] = useState<number | null>(null);
  if (!capture?.image_url) return null;
  const lines: any[] = capture.ocr?.lines || [];
  const conf: any[] = capture.confirmed || [];
  const norm = (s: string) => s.toLowerCase().replace(/\s+/g, "").replace(/x/g, "×");
  const keys = conf.flatMap((c) => [c.item, c.code, c.mat_no].filter(Boolean).map(norm));
  const hit = (t: string) => keys.some((k) => norm(t).includes(k) || k.includes(norm(t)));
  return (
    <div className="rounded-2xl overflow-hidden glass-soft">
      {capture.ar ? (
        <ArImage src={capture.image_url} labels={capture.ar} className={big ? "max-h-[30rem]" : "max-h-72"} scale={big ? 1 : 0.8} />
      ) : (
      <div className="relative">
        <img src={capture.image_url} className="w-full max-h-72 object-contain bg-black/30" alt="photo" />
        {lines.map((l, i) =>
          l.box ? (
            <div
              key={i}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              className={`absolute rounded border-2 ${hit(l.text) ? "border-amber-300 bg-amber-300/15 shadow-[0_0_18px_rgba(251,191,36,.6)]" : "border-white/40"}`}
              style={{ left: `${l.box[0] * 100}%`, top: `${l.box[1] * 100}%`, width: `${(l.box[2] - l.box[0]) * 100}%`, height: `${(l.box[3] - l.box[1]) * 100}%` }}
            >
              {hover === i && <div className="absolute -top-7 left-0 whitespace-nowrap text-[11px] bg-black/80 text-white px-2 py-0.5 rounded">{l.text} · {Math.round(l.score * 100)}%</div>}
            </div>
          ) : null,
        )}
      </div>
      )}
      <div className="p-3 text-xs text-white/80 flex flex-wrap gap-2 items-center">
        {conf.length ? (
          conf.map((c) => (
            <span key={c.item} className="px-2 py-0.5 rounded-full bg-amber-300/20 text-amber-100">
              {c.item} · {c.mat_no} · read from the label, confirmed in the registry
            </span>
          ))
        ) : (
          <span className="text-white/60">{capture.decision === "confirm" ? "number unclear: Helix asks before using it" : "no product code read on the label"}</span>
        )}
      </div>
    </div>
  );
}
