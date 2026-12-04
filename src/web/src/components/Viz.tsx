import { Fragment, useState } from "react";
import { SUBSTRATE_LABEL, Viz } from "../api";
import type { SourceRef } from "./SourceViewer";

type Open = (r: SourceRef) => void;
const fmt = (x: any) => (x === null || x === undefined ? "—" : typeof x === "number" && Number.isInteger(x) ? String(x) : String(x).replace(".", ","));

function Card({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-lg border border-zinc-200 shadow-sm">
      <div className="px-4 py-2 border-b border-zinc-100 flex items-baseline gap-3">
        <h3 className="text-sm font-semibold text-zinc-800">{title}</h3>
        {note && <span className="text-[11px] text-zinc-500">{note}</span>}
      </div>
      <div className="p-4 overflow-x-auto">{children}</div>
    </div>
  );
}

function ProductTable({ d, onOpen }: { d: any; onOpen: Open }) {
  const rows: any[] = d.rows || [];
  const hl = new Set<string>(d.highlight || []);
  const asked = new Set<string>(d.asked_numbers || []);
  const clamp = !!d.has_clamp;
  const ghostAt = d.ghost ? rows.findIndex((r) => (r.length_mm ?? 0) > (d.ghost_length ?? 0)) : -1;
  const cols = clamp ? 7 : 6;
  const ghostRow = (
    <tr key="ghost" className="bg-red-50 text-red-700 italic border-y border-dashed border-red-300">
      <td className="px-2 py-1 mono">{d.ghost}</td>
      <td className="px-2 py-1 text-right">{fmt(d.ghost_length)}</td>
      <td className="px-2 py-1 font-semibold not-italic" colSpan={cols - 2}>
        not in range: this length is not documented
      </td>
    </tr>
  );
  const stop = (e: React.MouseEvent, f: () => void) => (e.stopPropagation(), f());
  const numCls = (n: string) => `mono ${asked.has(n) ? "bg-amber-300 rounded px-1 font-bold" : ""}`;
  const maxCL = Math.max(1, ...rows.map((r) => r.cl_max_mm ?? 0));
  return (
    <Card title={`Product range${d.code ? ` · ${d.code}` : ""}`} note="Mat.-Nr. = product sheet · Art.-Nr. = catalogue · click any cell to open its source page">
      <table className="text-sm w-full">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-zinc-500">
            <th className="px-2 py-1">Item</th>
            <th className="px-2 py-1 text-right">L mm</th>
            {clamp && <th className="px-2 py-1">Clamping range</th>}
            <th className="px-2 py-1 text-right">PU</th>
            <th className="px-2 py-1">Mat.-Nr. (sheet)</th>
            <th className="px-2 py-1">Art.-Nr. (catalogue)</th>
            <th className="px-2 py-1">Note</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <Fragment key={r.item}>
              {i === ghostAt && ghostRow}
              <tr
                onClick={() => onOpen({ doc_id: r.doc_id, page: r.page, quote: r.item })}
                className={`cursor-pointer border-t border-zinc-100 hover:bg-zinc-50 ${hl.has(r.item) ? "bg-amber-100 font-semibold" : ""}`}
              >
                <td className="px-2 py-1 mono">{r.item}</td>
                <td className="px-2 py-1 text-right">{fmt(r.length_mm)}</td>
                {clamp && (
                  <td className="px-2 py-1">
                    {r.cl_min_mm != null && r.cl_max_mm != null ? (
                      <div className="flex items-center gap-2" title="clamping length from the product sheet">
                        <div className="relative h-2 w-28 bg-zinc-100 rounded">
                          <div className="absolute h-2 bg-emerald-500/70 rounded" style={{ left: `${(r.cl_min_mm / maxCL) * 100}%`, width: `${Math.max(2, ((r.cl_max_mm - r.cl_min_mm) / maxCL) * 100)}%` }} />
                        </div>
                        <span className="text-xs">{fmt(r.cl_min_mm)}–{fmt(r.cl_max_mm)}</span>
                      </div>
                    ) : (
                      <span className="text-xs text-zinc-400">not documented</span>
                    )}
                  </td>
                )}
                <td className="px-2 py-1 text-right">{fmt(r.packing_unit)}</td>
                <td className="px-2 py-1" onClick={(e) => stop(e, () => onOpen({ doc_id: r.doc_id, page: r.page, quote: r.mat_no }))}>
                  <span className={numCls(r.mat_no)}>{r.mat_no ?? "—"}</span>
                </td>
                <td className="px-2 py-1">
                  {(r.art_nos || []).length === 0 && <span className="text-xs text-zinc-400">—</span>}
                  {(r.art_nos || []).map((a: any) => (
                    <button
                      key={a.number + a.catalogue}
                      onClick={(e) => stop(e, () => onOpen({ doc_id: a.doc_id, page: a.page, quote: a.number }))}
                      className="mr-2 text-left hover:underline"
                      title={`${a.catalogue}, p. ${a.page}`}
                    >
                      <span className={numCls(a.number)}>{a.number}</span>
                      <span className="text-[10px] text-zinc-500 ml-1">
                        {a.catalogue.replace(" 2025", "")} p.{a.page}
                        {a.number !== r.mat_no && r.mat_no ? " ≠ sheet" : ""}
                      </span>
                    </button>
                  ))}
                </td>
                <td className="px-2 py-1 text-xs text-zinc-500">
                  {[r.description, r.colour, r.discontinued ? "discontinued" : null].filter(Boolean).join(" · ")}
                </td>
              </tr>
            </Fragment>
          ))}
          {d.ghost && ghostAt === -1 && ghostRow}
        </tbody>
      </table>
    </Card>
  );
}

const CELL: Record<string, { sym: string; cls: string; label: string }> = {
  documented: { sym: "✓", cls: "text-emerald-700 bg-emerald-50", label: "documented" },
  not_intended: { sym: "✗", cls: "text-red-600 bg-red-50", label: "not intended (product sheet lists other substrates)" },
  not_documented: { sym: "—", cls: "text-zinc-400", label: "not documented" },
};

function CompatMatrix({ d, onOpen }: { d: any; onOpen: Open }) {
  const cells: any[] = d.cells || [];
  const get = (c: string, s: string) => cells.find((x) => x.code === c && x.substrate === s);
  const hl = d.highlight || {};
  const combos = d.mode === "combinations";
  return (
    <Card
      title={combos ? `Combinations for ${d.fastener}` : "Substrate compatibility"}
      note={combos ? "System and Product Overview: components × substrates · click a cell for its source" : "✓ documented · ✗ not intended · — not documented · click a cell for its source"}
    >
      <table className="text-sm">
        <thead>
          <tr className="text-[11px] uppercase tracking-wide text-zinc-500">
            <th className="px-2 py-1 text-left">{combos ? "Component" : "Product"}</th>
            {(d.substrates || []).map((s: string) => (
              <th key={s} className={`px-3 py-1 ${hl.substrate === s ? "text-amber-700 bg-amber-50" : ""}`}>
                {SUBSTRATE_LABEL[s] ?? s}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {(d.codes || []).map((c: string) => (
            <tr key={c} className={`border-t border-zinc-100 ${hl.code === c ? "bg-amber-50" : ""}`}>
              <td className="px-2 py-1 mono font-medium">{c}</td>
              {(d.substrates || []).map((s: string) => {
                const x = get(c, s);
                const st = CELL[x?.status ?? "not_documented"] ?? CELL.not_documented;
                return (
                  <td
                    key={s}
                    title={`${c} · ${SUBSTRATE_LABEL[s] ?? s}: ${st.label}${x?.via ? ` (${x.via.replace("_", " ")})` : ""}`}
                    onClick={() => x?.doc_id && onOpen({ doc_id: x.doc_id, page: x.page, quote: c })}
                    className={`px-3 py-1 text-center ${st.cls} ${x?.doc_id ? "cursor-pointer hover:ring-1 hover:ring-zinc-400" : ""} ${
                      hl.code === c && hl.substrate === s ? "ring-2 ring-amber-500 rounded font-bold" : ""
                    }`}
                  >
                    {st.sym}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {combos && (d.combine_with || []).length > 0 && (
        <div className="mt-3 text-xs">
          <div className="font-semibold text-zinc-500 uppercase mb-1">Products to combine with (product sheet)</div>
          <div className="flex flex-wrap gap-1">
            {d.combine_with.map((r: any) => (
              <button key={r.code} title={r.description ?? ""} onClick={() => onOpen({ doc_id: r.doc_id, page: r.page, quote: r.code })} className="mono px-1.5 py-0.5 rounded border border-zinc-200 hover:bg-amber-50">
                {r.code}
              </button>
            ))}
          </div>
        </div>
      )}
    </Card>
  );
}

export function SelectionViz({ d, onOpen }: { d: any; onOpen: Open }) {
  const b = d.best;
  if (!b)
    return (
      <Card title="Selection">
        <div className="text-sm text-zinc-600">No documented combination covers {fmt(d.buildup_mm)} mm on {SUBSTRATE_LABEL[d.substrate] ?? d.substrate}.</div>
      </Card>
    );
  const maxCL = Math.max(b.clamp_max_mm, d.buildup_mm) * 1.15;
  const W = 520,
    H = 260,
    x0 = 40,
    y = (mm: number) => 30 + (H - 70) * (1 - mm / maxCL);
  return (
    <Card title="Selection: build-up → fastener + sleeve" note="schematic, not to scale; every value from the combination table">
      <div className="flex flex-wrap gap-6">
        <svg width={W} height={H} className="shrink-0">
          {/* substrate */}
          <rect x={x0} y={y(0)} width={300} height={28} fill="#a1a1aa" />
          <text x={x0 + 8} y={y(0) + 18} fontSize="12" fill="white">
            {SUBSTRATE_LABEL[d.substrate] ?? d.substrate}
          </text>
          {/* build-up */}
          <rect x={x0} y={y(d.buildup_mm)} width={300} height={y(0) - y(d.buildup_mm)} fill="#fde68a" stroke="#d97706" />
          <text x={x0 + 8} y={(y(d.buildup_mm) + y(0)) / 2} fontSize="12" fill="#92400e">
            insulation / build-up {fmt(d.buildup_mm)} mm
          </text>
          <text x={x0} y={H - 4} fontSize="10" fill="#71717a" fontStyle="italic">
            schematic, not to scale
          </text>
          <rect x={x0} y={y(d.buildup_mm) - 6} width={300} height={6} fill="#3f3f46" />
          <text x={x0 + 8} y={y(d.buildup_mm) - 10} fontSize="11" fill="#3f3f46">
            membrane
          </text>
          {/* clamping range bar */}
          <rect x={x0 + 340} y={y(b.clamp_max_mm)} width={26} height={y(b.clamp_min_mm) - y(b.clamp_max_mm)} fill="#10b981" opacity="0.75" />
          <line x1={x0 + 330} x2={x0 + 376} y1={y(d.buildup_mm)} y2={y(d.buildup_mm)} stroke="#d97706" strokeWidth="2" strokeDasharray="4 3" />
          <text x={x0 + 372} y={y(b.clamp_max_mm) + 4} fontSize="11">
            {fmt(b.clamp_max_mm)} mm
          </text>
          <text x={x0 + 372} y={y(b.clamp_min_mm) + 4} fontSize="11">
            {fmt(b.clamp_min_mm)} mm
          </text>
          <text x={x0 + 330} y={H - 8} fontSize="11" fill="#065f46">
            clamping range
          </text>
          {/* fastener + sleeve glyph */}
          <rect x={x0 + 250} y={y(d.buildup_mm) - 10} width={22} height={8} fill="#52525b" />
          <rect x={x0 + 256} y={y(d.buildup_mm) - 2} width={10} height={Math.max(8, y(d.buildup_mm - b.sleeve_length_mm) - y(d.buildup_mm))} fill="#e4e4e7" stroke="#52525b" />
          <line x1={x0 + 261} x2={x0 + 261} y1={y(d.buildup_mm)} y2={y(0) + 18} stroke="#18181b" strokeWidth="3" />
        </svg>
        {d.image && (
          <figure className="w-[260px] shrink-0">
            <img src={d.image.url} alt={d.image.caption} className="w-full rounded border border-zinc-200 bg-white" loading="lazy" />
            <figcaption className="text-[11px] text-zinc-600 mt-1">
              <div className="mono">{d.image.caption}</div>
              <div className="text-zinc-500 italic">schematic, not to scale · official SFS render ({d.image.name})</div>
            </figcaption>
          </figure>
        )}
        <div className="text-sm flex-1 min-w-[240px]">
          <div className="font-semibold mb-1">Parts list</div>
          <table className="w-full">
            <tbody>
              <tr className="cursor-pointer hover:bg-zinc-50" onClick={() => onOpen({ doc_id: b.f_doc, page: b.f_page, quote: b.fastener_item })}>
                <td className="py-1 mono">{b.fastener_item}</td>
                <td className="py-1 mono">{b.f_matno}</td>
                <td className="py-1 text-right">PU {b.f_pu}</td>
              </tr>
              {(d.sleeve_items || []).map((s: any) => (
                <tr key={s.item} className="cursor-pointer hover:bg-zinc-50" onClick={() => onOpen({ doc_id: s.doc_id, page: s.page, quote: s.item })}>
                  <td className="py-1 mono">{s.item}</td>
                  <td className="py-1 mono">{s.mat_no}</td>
                  <td className="py-1 text-right">PU {s.packing_unit}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button className="mt-2 text-xs underline text-zinc-600" onClick={() => onOpen({ doc_id: b.src_doc, page: b.src_page, quote: String(b.sleeve_length_mm) })}>
            open combination table
          </button>
          {d.alternatives?.length > 0 && (
            <div className="mt-3">
              <div className="font-semibold text-xs text-zinc-500 uppercase">Clamping ranges (chosen first, then alternatives)</div>
              <ClampChart rows={[b, ...d.alternatives.filter((a: any) => a.fastener_item !== b.fastener_item || a.sleeve_length_mm !== b.sleeve_length_mm || a.sleeve_type !== b.sleeve_type).slice(0, 4)]} buildup={d.buildup_mm} onOpen={onOpen} />
            </div>
          )}
          {d.preassembled?.length > 0 && (
            <div className="mt-3">
              <div className="font-semibold text-xs text-zinc-500 uppercase">Pre-assembled</div>
              {d.preassembled.slice(0, 4).map((p: any) => (
                <div key={p.item} className="text-xs mono cursor-pointer hover:underline" onClick={() => onOpen({ doc_id: p.doc_id, page: p.page, quote: p.item })}>
                  {p.item} ({fmt(p.cl_min_mm)}–{fmt(p.cl_max_mm)} mm) · {p.mat_no}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

function RpmChart({ d, onOpen }: { d: any; onOpen: Open }) {
  const docBars: any[] = d.bars || [];
  // an asked substrate without a documented speed is shown as a gap, never filled in
  const bars: any[] = d.highlight && !docBars.some((b) => b.label === d.highlight) ? [...docBars, { label: d.highlight, gap: true }] : docBars;
  const max = Math.max(3500, ...docBars.map((b) => b.max));
  return (
    <Card title={`Installation: ${d.code ?? ""}`} note="setting speed per substrate (product sheet)">
      <svg width={560} height={40 + bars.length * 36}>
        {[0, 1000, 2000, 3000].map((t) => (
          <g key={t}>
            <line x1={120 + (t / max) * 400} x2={120 + (t / max) * 400} y1={10} y2={20 + bars.length * 36} stroke="#e4e4e7" />
            <text x={120 + (t / max) * 400} y={32 + bars.length * 36} fontSize="10" textAnchor="middle" fill="#71717a">
              {t}
            </text>
          </g>
        ))}
        {bars.map((b, i) => (
          <g key={i} className={b.gap ? "" : "cursor-pointer"} onClick={() => !b.gap && onOpen({ doc_id: b.doc_id, page: b.page, quote: `${b.min}` })}>
            <text x={110} y={30 + i * 36} fontSize="12" textAnchor="end" fill={d.highlight === b.label ? "#b45309" : "#27272a"}>
              {SUBSTRATE_LABEL[b.label] ?? b.label}
            </text>
            {b.gap ? (
              <>
                <rect x={120} y={16 + i * 36} width={400} height={20} rx={3} fill="none" stroke="#f87171" strokeDasharray="5 4" />
                <text x={128} y={30 + i * 36} fontSize="11" fill="#dc2626">
                  not documented for this substrate
                </text>
              </>
            ) : (
              <>
                <rect x={120 + (b.min / max) * 400} y={16 + i * 36} width={((b.max - b.min) / max) * 400} height={20} rx={3} fill={d.highlight === b.label ? "#f59e0b" : "#a1a1aa"} />
                <text x={124 + (b.max / max) * 400} y={30 + i * 36} fontSize="11">
                  {b.min}–{b.max} rpm
                </text>
              </>
            )}
          </g>
        ))}
      </svg>
      <div className="flex flex-wrap gap-2 mt-2">
        {(d.requirements || []).map((r: any, i: number) => (
          <span key={i} className={`text-xs px-2 py-0.5 rounded border ${r.param === "no_impact_tool" ? "border-red-300 bg-red-50 text-red-700" : "border-zinc-300"}`}>
            {r.param === "no_impact_tool" ? "no impact tool" : `${r.param.replace(/_/g, " ")}: ${r.value} ${r.unit ?? ""}`}
          </span>
        ))}
      </div>
    </Card>
  );
}

function PullthroughChart({ d, onOpen }: { d: any; onOpen: Open }) {
  const pts: any[] = d.tested || [];
  const ths: number[] = Array.from(new Set<number>([...pts.map((p) => p.thickness_mm), ...(d.asked_thickness_mm ? [d.asked_thickness_mm] : [])])).sort((a, b) => a - b);
  const maxN = Math.max(1, ...pts.map((p) => p.max_n));
  const H = 150;
  const [sel, setSel] = useState<number | null>(null);
  const cur = pts.find((p) => p.thickness_mm === (sel ?? d.asked_thickness_mm)) ?? null;
  return (
    <Card title={`isoweld pull-through · ${d.membrane}`} note="range of (limited) design values per tested thickness · untested = gap, never extrapolated">
      <div className="flex items-end gap-3" style={{ height: H + 40 }}>
        {ths.map((t) => {
          const p = pts.find((x) => x.thickness_mm === t);
          const asked = t === d.asked_thickness_mm;
          return (
            <div key={t} className="flex flex-col items-center gap-1 w-20 cursor-pointer" onClick={() => setSel(t)}>
              {p ? (
                <>
                  <div className="text-[10px] text-zinc-600">
                    {Math.round(p.min_n)}–{Math.round(p.max_n)} N
                  </div>
                  <div className="relative w-8 bg-zinc-100 rounded" style={{ height: H }}>
                    <div
                      className={`absolute w-8 rounded ${asked ? "bg-amber-500" : "bg-emerald-500/70"}`}
                      style={{ bottom: (p.min_n / maxN) * H, height: Math.max(3, ((p.max_n - p.min_n) / maxN) * H) }}
                    />
                  </div>
                </>
              ) : (
                <div className={`w-8 border-2 border-dashed rounded ${asked ? "border-red-400 bg-red-50" : "border-zinc-300"} flex items-center justify-center`} style={{ height: H }}>
                  <span className="text-[9px] text-red-600 [writing-mode:vertical-rl]">not tested</span>
                </div>
              )}
              <div className={`text-xs ${asked ? "font-bold text-amber-700" : ""}`}>{fmt(t)} mm</div>
            </div>
          );
        })}
      </div>
      {cur && (
        <table className="text-xs mt-3 w-full">
          <thead>
            <tr className="text-left text-zinc-500">
              <th>Membrane ({fmt(cur.thickness_mm)} mm)</th>
              <th>OEM</th>
              <th className="text-right">design N</th>
              <th className="text-right">limited N</th>
            </tr>
          </thead>
          <tbody>
            {cur.products.map((x: any, i: number) => (
              <tr key={i} className="border-t border-zinc-100 cursor-pointer hover:bg-zinc-50" onClick={() => onOpen({ doc_id: x.doc_id, page: x.page, quote: x.product, label: x.cell })}>
                <td>{x.product}</td>
                <td>{x.oem}</td>
                <td className="text-right">{fmt(Math.round(x.design_n))}</td>
                <td className="text-right">{x.limited_n == null ? "—" : fmt(Math.round(x.limited_n))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="text-[11px] text-zinc-500 mt-2">{d.note}</div>
    </Card>
  );
}

function ClampChart({ rows, buildup, onOpen }: { rows: any[]; buildup: number; onOpen: Open }) {
  const max = Math.max(buildup, ...rows.map((r) => r.clamp_max_mm)) * 1.1;
  const W = 420;
  const x = (mm: number) => 150 + (mm / max) * (W - 160);
  return (
    <svg width={W} height={24 + rows.length * 22} className="mt-2">
      <line x1={x(buildup)} x2={x(buildup)} y1={4} y2={12 + rows.length * 22} stroke="#d97706" strokeDasharray="4 3" strokeWidth={2} />
      <text x={x(buildup) + 3} y={20 + rows.length * 22} fontSize="10" fill="#b45309">
        {fmt(buildup)} mm
      </text>
      {rows.map((r, i) => {
        const ok = r.clamp_min_mm <= buildup && buildup <= r.clamp_max_mm;
        return (
          <g key={i} className="cursor-pointer" onClick={() => onOpen({ doc_id: r.src_doc, page: r.src_page, quote: String(r.sleeve_length_mm) })}>
            <text x={145} y={18 + i * 22} fontSize="10" textAnchor="end" className="mono">
              {r.fastener_item} + {r.sleeve_type} {fmt(r.sleeve_length_mm)}
            </text>
            <rect x={x(r.clamp_min_mm)} y={8 + i * 22} width={Math.max(2, x(r.clamp_max_mm) - x(r.clamp_min_mm))} height={13} rx={2} fill={i === 0 ? "#10b981" : ok ? "#6ee7b7" : "#d4d4d8"} />
          </g>
        );
      })}
    </svg>
  );
}

function Checklist({ d, onPick }: { d: any; onPick: (s: string) => void }) {
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState<Record<string, string>>({});
  const missing: string[] = d.missing || [];
  const done = missing.every((m) => chosen[m]);
  const set = (m: string, v: string) => setChosen({ ...chosen, [m]: chosen[m] === v ? "" : v });
  return (
    <Card title="To answer this I need" note="quick picks come from the registry; pick one per line, then ask again">
      {missing.map((m) => {
        const all: string[] = d.quick_picks?.[m] || [];
        const f = (filter[m] || "").toLowerCase();
        const shown = all.filter((c) => !f || c.toLowerCase().includes(f));
        return (
          <div key={m} className="mb-3">
            <div className="text-sm flex items-center gap-2">
              <span>{chosen[m] ? "☑" : "☐"}</span>
              <span>{d.questions?.[m] ?? m}</span>
              {chosen[m] && <span className="mono text-emerald-700">{chosen[m]}</span>}
            </div>
            {all.length > 0 ? (
              <>
                {all.length > 16 && (
                  <input placeholder="filter…" className="mt-1 text-xs border rounded px-2 py-0.5 w-40" value={filter[m] || ""} onChange={(e) => setFilter({ ...filter, [m]: e.target.value })} />
                )}
                <div className="flex flex-wrap gap-1 mt-1 max-h-28 overflow-y-auto">
                  {shown.map((c) => (
                    <button key={c} onClick={() => set(m, c)} className={`text-xs mono px-2 py-0.5 rounded border ${chosen[m] === c ? "bg-amber-400 border-amber-500" : "border-zinc-300 hover:bg-amber-50"}`}>
                      {SUBSTRATE_LABEL[c] ?? c}
                    </button>
                  ))}
                </div>
              </>
            ) : (
              <input
                placeholder={m === "buildup_mm" ? "mm" : "type it"}
                className="mt-1 text-xs border rounded px-2 py-0.5 w-32"
                value={chosen[m] || ""}
                onChange={(e) => setChosen({ ...chosen, [m]: e.target.value ? e.target.value + (m === "buildup_mm" && /^\d+$/.test(e.target.value) ? " mm" : "") : "" })}
              />
            )}
          </div>
        );
      })}
      <button
        disabled={!missing.some((m) => chosen[m])}
        onClick={() => onPick(missing.filter((m) => chosen[m]).map((m) => (m === "substrate" ? SUBSTRATE_LABEL[chosen[m]] ?? chosen[m] : chosen[m])).join(", "))}
        className="text-sm px-3 py-1 rounded bg-zinc-900 text-white disabled:opacity-40"
      >
        {done ? "Ask again with these" : "Ask again with what I picked"}
      </button>
    </Card>
  );
}

function NotDocumented({ d, onOpen }: { d: any; onOpen: Open }) {
  const docs: any[] = d.documented || [];
  return (
    <Card title="Not in the technical documents" note="the assistant declines instead of guessing">
      <div className="grid md:grid-cols-3 gap-3 text-sm">
        <div className="rounded border border-red-200 bg-red-50 p-3">
          <div className="text-[11px] uppercase tracking-wide text-red-700 mb-1">Asked</div>
          <div className="text-zinc-800">{d.asked || "—"}</div>
          <div className="text-xs text-red-700 mt-2">{d.why}</div>
        </div>
        <div className="rounded border border-emerald-200 bg-emerald-50 p-3">
          <div className="text-[11px] uppercase tracking-wide text-emerald-700 mb-1">What is documented</div>
          {docs.length === 0 && <div className="text-xs text-zinc-500">nothing related in the registry</div>}
          {docs.map((x, i) => (
            <div key={i} className={`text-xs mb-1 ${x.doc_id ? "cursor-pointer hover:underline" : ""}`} onClick={() => x.doc_id && onOpen({ doc_id: x.doc_id, page: x.page, quote: String(x.value).split(" ")[0] })}>
              <span className="text-zinc-600">{x.label}: </span>
              <span className="mono font-medium">{x.value}</span>
            </div>
          ))}
        </div>
        <div className="rounded border border-zinc-200 p-3">
          <div className="text-[11px] uppercase tracking-wide text-zinc-500 mb-1">Go to instead</div>
          <div className="font-medium">{d.redirect}</div>
        </div>
      </div>
    </Card>
  );
}

const PREDRILL: Record<string, [string, string]> = {
  Yes: ["pre-drill", "bg-red-100 text-red-800"],
  "Yes*": ["pre-drill recommended *", "bg-amber-100 text-amber-800"],
  No: ["no pre-drilling", "bg-emerald-100 text-emerald-800"],
  "No*": ["no pre-drilling *", "bg-emerald-50 text-emerald-700"],
  "N/A": ["not applicable", "bg-zinc-100 text-zinc-500"],
};

function PredrillTable({ d, onOpen }: { d: any; onOpen: Open }) {
  const rows: any[] = d.rows || [];
  return (
    <Card title={`Pre-drilling · ${d.board ?? ""}${d.thickness_mm ? ` ${fmt(d.thickness_mm)} mm` : ""}`} note={`hardboard recommendations table${d.matched === false ? " · asked thickness not in the table, all rows shown" : ""} · click a row for its source`}>
      <table className="text-xs w-full">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-zinc-500">
            <th className="px-2 py-1">System</th>
            <th className="px-2 py-1">Membrane</th>
            <th className="px-2 py-1">Cover board</th>
            <th className="px-2 py-1">Roof board</th>
            <th className="px-2 py-1">Fastener</th>
            <th className="px-2 py-1">Pre-drilling</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const [lbl, cls] = PREDRILL[r.value] ?? [r.value, ""];
            return (
              <tr key={i} className={`border-t border-zinc-100 cursor-pointer hover:bg-zinc-50 ${d.system && r.system === d.system ? "font-medium" : ""}`} onClick={() => onOpen({ doc_id: r.doc_id, page: r.page, quote: r.cover_board })}>
                <td className="px-2 py-1">
                  {r.system}® <span className="text-zinc-500">{r.system_type}</span>
                </td>
                <td className="px-2 py-1">{r.membrane}</td>
                <td className="px-2 py-1 mono">{r.cover_board}</td>
                <td className="px-2 py-1 mono">{r.roof_board}</td>
                <td className="px-2 py-1">{r.fastener_material}</td>
                <td className="px-2 py-1">
                  <span className={`px-1.5 py-0.5 rounded ${cls}`} title={r.note ?? ""}>
                    {lbl}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Card>
  );
}

const KIND_STYLE: Record<string, string> = { seam: "bg-sky-100 text-sky-800", field: "bg-violet-100 text-violet-800" };

function Comparison({ d, onOpen }: { d: any; onOpen: Open }) {
  if (d.mode === "products") {
    return (
      <Card title="Product comparison" note={`attribute: ${d.attr ?? "material"} · from the product sheets`}>
        <div className="grid md:grid-cols-3 gap-3">
          {(d.products || []).map((p: any, i: number) => (
            <div key={p.code} className={`border rounded p-3 cursor-pointer hover:bg-zinc-50 ${i === 0 ? "border-amber-400" : "border-zinc-200"}`} onClick={() => onOpen({ doc_id: p.doc_id, page: p.page, quote: p.material })}>
              <div className="font-semibold mono">{p.code}</div>
              <div className="text-xs text-zinc-500 mb-1">{p.family?.replace("_", " ")}</div>
              <Attr k="Material" v={p.material} />
              <Attr k="Corrosion protection" v={p.coating} />
              <Attr k="Substrates" v={(p.substrates || []).map((s: string) => SUBSTRATE_LABEL[s] ?? s).join(", ")} />
            </div>
          ))}
        </div>
      </Card>
    );
  }
  const systems = d.systems || {};
  return (
    <Card title="System comparison" note="System and Product Overview · click a card or component to open the source">
      <div className="grid md:grid-cols-3 gap-3">
        {Object.entries(systems).map(([s, c]: any) => (
          <div key={s} className="border border-zinc-200 rounded p-3 flex flex-col gap-2">
            <div className="flex items-center gap-2 cursor-pointer" onClick={() => onOpen({ doc_id: c.doc_id, page: c.page, quote: c.system_type })}>
              <div className="font-semibold text-lg">{s}®</div>
              <span className={`text-[11px] px-2 py-0.5 rounded ${KIND_STYLE[c.kind] ?? "bg-zinc-100"}`}>{c.kind === "seam" ? "seam fastening" : c.kind === "field" ? "field fastening" : c.system_type}</span>
            </div>
            {(c.subsystems || []).map((g: any) => (
              <div key={g.name} className="text-xs">
                <div className="font-medium text-zinc-700">{g.name}</div>
                <div className="flex flex-wrap gap-1 mt-1">
                  {g.components.map((x: any) => (
                    <button key={x.code} title={x.type} onClick={() => onOpen({ doc_id: c.doc_id, page: c.page, quote: x.code })} className="mono px-1.5 py-0.5 rounded border border-zinc-200 hover:bg-amber-50">
                      {x.code}
                    </button>
                  ))}
                </div>
              </div>
            ))}
            <Attr k="Substrates" v={(c.substrates || []).map((x: string) => SUBSTRATE_LABEL[x] ?? x).join(", ")} />
            <Attr k="Fastener material" v={(c.materials || []).join(", ")} />
          </div>
        ))}
      </div>
    </Card>
  );
}

function Attr({ k, v }: { k: string; v?: string | null }) {
  return (
    <div className="text-xs">
      <span className="text-zinc-500">{k}: </span>
      <span>{v || "not documented"}</span>
    </div>
  );
}

function VisionCandidates({ d, onLabel }: { d: any; onLabel?: (t: string) => void }) {
  const [typed, setTyped] = useState("");
  return (
    <Card title="Photo" note="identity only from printed codes; appearance gives candidates, never a confirmed product">
      <div className="text-sm space-y-1">
        <div>
          <span className="text-zinc-500">Label text read:</span> <span className="mono">{d.label?.text || "—"}</span>
        </div>
        <div>
          <span className="text-zinc-500">Object:</span> {d.label?.object || "—"}
        </div>
        <div>
          <span className="text-zinc-500">Decision:</span> <b>{d.decision}</b>
        </div>
        {(d.exact || []).map((e: any) => (
          <div key={e.item} className="mono text-emerald-700">
            ✓ {e.item} · {e.mat_no} ({e.via})
          </div>
        ))}
        {d.label_unread && (
          <div className="text-xs text-red-700">
            The label could not be read ({d.label?.error?.includes("offline") ? "offline" : "vision model unavailable"}). Type the number or code from the box:
            <form
              className="flex gap-2 mt-1"
              onSubmit={(e) => {
                e.preventDefault();
                typed.trim() && onLabel?.(typed.trim());
              }}
            >
              <input value={typed} onChange={(e) => setTyped(e.target.value)} className="border rounded px-2 py-0.5 mono text-zinc-900" placeholder="e.g. 2156413 or BS-6,1×300" />
              <button className="px-2 rounded bg-zinc-900 text-white">check label</button>
            </form>
          </div>
        )}
        {(d.candidates || []).map((c: any) => (
          <div key={c.code} className="mono">
            ? {c.code} · similarity {c.similarity?.toFixed?.(2)}
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function VizPanel({ viz, data, onOpen, onPick, onLabel }: { viz: Viz; data: any; onOpen: Open; onPick: (s: string) => void; onLabel?: (t: string) => void }) {
  if (!viz || viz.type === "none" || !data) return null;
  switch (viz.type) {
    case "product_table":
      return <ProductTable d={data} onOpen={onOpen} />;
    case "compat_matrix":
      return data.cells ? <CompatMatrix d={data} onOpen={onOpen} /> : null;
    case "selection":
      return <SelectionViz d={data} onOpen={onOpen} />;
    case "range_chart":
      return viz.metric === "pullthrough" ? <PullthroughChart d={data} onOpen={onOpen} /> : <RpmChart d={data} onOpen={onOpen} />;
    case "checklist":
      return <Checklist d={data} onPick={onPick} />;
    case "not_documented":
      return <NotDocumented d={data} onOpen={onOpen} />;
    case "comparison":
      return data.systems || data.products ? <Comparison d={data} onOpen={onOpen} /> : null;
    case "predrill_table":
      return <PredrillTable d={data} onOpen={onOpen} />;
    case "vision_candidates":
      return <VisionCandidates d={data} onLabel={onLabel} />;
    default:
      return null;
  }
}
