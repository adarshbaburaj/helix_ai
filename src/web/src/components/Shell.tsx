import { useEffect, useRef, useState } from "react";
import { getJSON, setOffline } from "../api";

export const userName = () => localStorage.getItem("helix-user") || "";

/** Shared glass top bar for every view (Chat and the classic tabs). */
export function TopBar({ nav, current, onNav, live, extra }: { nav: string[]; current: string; onNav: (t: string) => void; live: boolean; extra?: React.ReactNode }) {
  const [graph, setGraph] = useState(location.hash === "#memory");
  const [off, setOff] = useState(false);
  const [user, setUser] = useState(userName());
  useEffect(() => {
    getJSON("/api/offline").then((d) => setOff(!!d.offline)).catch(() => {});
  }, []);
  return (
    <>
      <div className="flex items-center justify-between px-6 pt-5 pb-3 text-white">
        <div className="flex items-center gap-3">
          <button onClick={() => onNav("Chat")} className="w-12 h-12 rounded-full bg-white text-zinc-900 flex items-center justify-center shadow-lg" title="home">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" />
            </svg>
          </button>
          <div className="font-semibold tracking-tight text-lg">
            helix<span className="text-amber-300">.</span>
          </div>
        </div>
        <div className="glass rounded-full p-1 flex gap-1">
          {nav.map((t) => (
            <button key={t} onClick={() => onNav(t)} className={`px-4 py-1.5 rounded-full text-sm ${t === current ? "bg-white text-zinc-900 font-semibold" : "text-white/75 hover:bg-white/10"}`}>
              {t}
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          {extra}
          <button onClick={() => setGraph(true)} className="glass rounded-full px-3 py-1.5 text-xs whitespace-nowrap text-white/85 hover:text-white" title="how the team memory answers repeat questions faster">
            ◎ memory graph
          </button>
          <button
            onClick={async () => setOff((await setOffline(!off)).offline)}
            className={`glass rounded-full px-3 py-1.5 text-xs whitespace-nowrap ${off ? "text-red-300" : "text-emerald-300"}`}
            title="Offline: no LLM calls; templates, registry lookups and the team memory keep working"
          >
            {off ? "○ offline" : "● online"}
          </button>
          <span className={`glass rounded-full px-3 py-1.5 text-xs whitespace-nowrap ${live ? "text-emerald-300" : "text-white/50"}`}>{live ? "● live" : "○ not live"}</span>
          <input
            value={user}
            onChange={(e) => {
              setUser(e.target.value);
              localStorage.setItem("helix-user", e.target.value);
            }}
            placeholder="your name"
            className="glass rounded-full px-3 py-1.5 text-xs w-28 bg-transparent text-white placeholder:text-white/45 outline-none"
            title="who is asking (used by the team memory)"
          />
        </div>
      </div>
      {graph && <MemoryGraph onClose={() => setGraph(false)} />}
    </>
  );
}

const KIND: Record<string, { c: string; r: number; label: string }> = {
  question: { c: "#fbbf24", r: 9, label: "question (answered once by the engine)" },
  reuse: { c: "#34d399", r: 6, label: "repeat question (answered from memory)" },
  person: { c: "#f472b6", r: 8, label: "person" },
  warmup: { c: "#c084fc", r: 8, label: "warm-up (demo + SFS practice questions)" },
  route: { c: "#2dd4bf", r: 7, label: "route the engine took" },
  product: { c: "#60a5fa", r: 6, label: "product" },
  topic: { c: "#93c5fd", r: 5, label: "substrate / membrane / system" },
  source: { c: "#e5e7eb", r: 5, label: "cited document page" },
  model: { c: "#a78bfa", r: 11, label: "model" },
  followup: { c: "#fb923c", r: 5, label: "follow-up someone needed" },
};

/** Force-directed view of the team answer memory (no library: a small spring simulation on an SVG). */
export function MemoryGraph({ onClose }: { onClose: () => void }) {
  const [g, setG] = useState<any>(null);
  const [hover, setHover] = useState<any>(null);
  const [, tick] = useState(0);
  const pos = useRef<Record<string, { x: number; y: number; vx: number; vy: number }>>({});
  const W = 1000,
    H = 620;
  useEffect(() => {
    getJSON("/api/field/memory/graph").then(setG).catch(() => setG({ nodes: [], edges: [], stats: {} }));
  }, []);
  useEffect(() => {
    if (!g) return;
    const P = pos.current;
    g.nodes.forEach((n: any, i: number) => {
      if (!P[n.id]) {
        const a = (i / g.nodes.length) * Math.PI * 2;
        P[n.id] = { x: W / 2 + Math.cos(a) * 220 + Math.random() * 20, y: H / 2 + Math.sin(a) * 200 + Math.random() * 20, vx: 0, vy: 0 };
      }
    });
    let raf = 0,
      it = 0;
    const step = () => {
      const ns = g.nodes;
      for (let i = 0; i < ns.length; i++)
        for (let j = i + 1; j < ns.length; j++) {
          const a = P[ns[i].id],
            b = P[ns[j].id];
          let dx = a.x - b.x,
            dy = a.y - b.y;
          const d2 = Math.max(80, dx * dx + dy * dy);
          const f = 2600 / d2;
          dx *= f / Math.sqrt(d2);
          dy *= f / Math.sqrt(d2);
          a.vx += dx;
          a.vy += dy;
          b.vx -= dx;
          b.vy -= dy;
        }
      for (const e of g.edges) {
        const a = P[e.s],
          b = P[e.t];
        if (!a || !b) continue;
        const L = e.kind === "similar" ? 70 : e.kind === "reused" ? 55 : 95;
        const dx = b.x - a.x,
          dy = b.y - a.y;
        const d = Math.max(1, Math.hypot(dx, dy));
        const f = (d - L) * 0.012;
        a.vx += (dx / d) * f;
        a.vy += (dy / d) * f;
        b.vx -= (dx / d) * f;
        b.vy -= (dy / d) * f;
      }
      for (const n of ns) {
        const p = P[n.id];
        p.vx += (W / 2 - p.x) * 0.002;
        p.vy += (H / 2 - p.y) * 0.002;
        p.x = Math.min(W - 20, Math.max(20, p.x + p.vx));
        p.y = Math.min(H - 20, Math.max(20, p.y + p.vy));
        p.vx *= 0.82;
        p.vy *= 0.82;
      }
      tick((t) => t + 1);
      if (++it < 400) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [g]);
  const P = pos.current;
  const s = g?.stats || {};
  return (
    <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-md flex items-center justify-center p-6" onClick={onClose}>
      <div className="glass rounded-[28px] w-full max-w-6xl text-white p-5" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-4 mb-3">
          <div>
            <div className="text-lg font-semibold">Team memory</div>
            <div className="text-xs text-white/60 max-w-2xl">
              A verified answer is stored once. When someone asks the same thing again (BGE-M3 similarity ≥ {s.threshold ?? 0.9}, same language, identical products / numbers / substrate),
              it is answered from memory: no LLM call. "Wrong" retires an answer; "unclear" makes the next person get a fresh one, with the follow-up the first person needed.
            </div>
          </div>
          <button onClick={onClose} className="text-white/60 hover:text-white text-xl leading-none">
            ×
          </button>
        </div>
        <div className="grid grid-cols-6 gap-2 mb-3">
          {[
            ["answers stored", `${s.answers ?? 0}${s.warmup_answers ? ` (${s.warmup_answers} warm-up)` : ""}`],
            ["answered from memory", `${s.reuses ?? 0}${s.hit_rate != null ? ` · ${Math.round(s.hit_rate * 100)}% hits` : ""}`],
            ["seconds saved", s.seconds_saved],
            ["LLM calls saved", s.llm_calls_saved],
            ["tokens saved", s.tokens_saved?.toLocaleString?.()],
            ["median: memory vs engine", s.avg_reuse_s != null ? `${s.avg_reuse_s} s vs ${s.avg_original_s} s` : "–"],
          ].map(([k, v]) => (
            <div key={k as string} className="rounded-2xl bg-white/8 border border-white/10 p-3">
              <div className="text-[11px] text-white/55">{k}</div>
              <div className="text-xl font-semibold tabular-nums">{v ?? 0}</div>
            </div>
          ))}
        </div>
        <div className="relative rounded-2xl bg-black/25 overflow-hidden">
          {!g && <div className="p-10 text-center text-white/60">loading…</div>}
          {g && g.nodes.length === 0 && <div className="p-10 text-center text-white/60">No answers stored yet: ask a few questions in Chat, then ask one again in other words.</div>}
          {g && g.nodes.length > 0 && (
            <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto">
              {g.edges.map((e: any, i: number) => {
                const a = P[e.s],
                  b = P[e.t];
                if (!a || !b) return null;
                const col = e.kind === "reused" ? "#34d399" : e.kind === "similar" ? "#fbbf24" : e.kind === "follow-up" ? "#fb923c" : "rgba(255,255,255,.18)";
                return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={col} strokeWidth={e.kind === "reused" || e.kind === "similar" ? 2 : 1} strokeDasharray={e.kind === "similar" ? "4 4" : undefined} />;
              })}
              {g.nodes.map((n: any) => {
                const p = P[n.id];
                const k = KIND[n.kind] || KIND.topic;
                if (!p) return null;
                const r = k.r + (n.kind === "question" ? Math.min(8, (n.uses || 0) * 2) : 0);
                return (
                  <g key={n.id} onMouseEnter={() => setHover(n)} onMouseLeave={() => setHover(null)} className="cursor-pointer">
                    {n.kind === "question" && n.uses > 0 && <circle cx={p.x} cy={p.y} r={r + 6} fill="none" stroke="#34d399" strokeOpacity=".5" className="ripple" style={{ transformOrigin: `${p.x}px ${p.y}px` }} />}
                    <circle cx={p.x} cy={p.y} r={r} fill={k.c} stroke="rgba(0,0,0,.35)" />
                    {(n.kind === "model" || n.kind === "person" || n.kind === "warmup" || n.kind === "product" || n.kind === "route") && (
                      <text x={p.x + r + 4} y={p.y + 4} fontSize="11" fill="#fff" opacity=".85">
                        {n.label}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          )}
          {hover && (
            <div className="absolute left-4 bottom-4 max-w-md rounded-2xl bg-black/80 p-3 text-xs fade-up">
              <div className="text-white/50 mb-1">{(KIND[hover.kind] || {}).label || hover.kind}</div>
              <div className="font-semibold text-sm">{hover.label}</div>
              {hover.kind === "question" && (
                <div className="text-white/75 mt-1">
                  {hover.answer}
                  <div className="mt-1 text-white/50">
                    first answer {hover.t_s ?? "?"} s · {hover.llm_calls ?? "?"} LLM calls · {hover.tokens ?? "?"} tokens · reused {hover.uses}× · 👍 {hover.helpful} · 🤔 {hover.unclear} · ✗ {hover.wrong}
                  </div>
                  <div className="mt-1 text-white/50">
                    {hover.lang?.toUpperCase()} · {hover.intent?.replace(/_/g, " ")} · confidence {hover.confidence}
                    {hover.cites?.length ? ` · sources: ${hover.cites.join("; ")}` : ""}
                  </div>
                </div>
              )}
              {hover.kind === "reuse" && (
                <div className="text-white/60 mt-1">
                  answered from memory in {hover.t_s} s (similarity {hover.similarity})
                </div>
              )}
              {hover.kind === "followup" && <div className="text-white/70 mt-1">{hover.answer}</div>}
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-3 mt-3 text-[11px] text-white/60">
          {Object.entries(KIND).map(([k, v]) => (
            <span key={k} className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full inline-block" style={{ background: v.c }} />
              {v.label}
            </span>
          ))}
          <span className="flex items-center gap-1.5">
            <span className="w-4 border-t-2 border-emerald-400 inline-block" /> reused
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-4 border-t-2 border-dashed border-amber-300 inline-block" /> similar questions
          </span>
        </div>
      </div>
    </div>
  );
}
