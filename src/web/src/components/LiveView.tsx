import { useEffect, useRef, useState } from "react";
import { getJSON } from "../api";

type Param = { label: string; value: string; substrate: string; src_doc: string; src_page: number };
type Card = {
  code: string;
  family?: string;
  summary: string;
  coating?: string;
  material?: string;
  use_on: string[];
  not_documented_on: string[];
  params: Param[];
  n_variants: number;
  src_doc?: string;
};
type Label = {
  box: [number, number, number, number];
  status: "confirmed" | "family" | "check" | "unknown";
  lines: string[];
  item?: string;
  code?: string;
  mat_no?: string;
  packing_unit?: number;
  length_mm?: number;
  item_src?: { doc: string; page: number };
  near: { read: string; candidates: { number: string; item: string }[] }[];
  unknown: string[];
  card?: Card;
};
type Result = { labels: Label[]; t_ocr_s?: number; t_total_s?: number; frame_n?: number; frame_age_s?: number; waiting?: boolean };

const COLOR: Record<Label["status"], string> = {
  confirmed: "#22c55e",
  family: "#f59e0b",
  check: "#f97316",
  unknown: "#ef4444",
};
const SUB_ICON: Record<string, string> = { steel: "🔩 steel", timber: "🪵 timber", concrete: "🧱 concrete", aerated_concrete: "aerated concrete" };
const HOLD_MS = 1200; // keep the last boxes this long when a frame reads nothing (motion blur), so they do not flicker

function tagText(l: Label) {
  if (l.status === "unknown") return `not in SFS registry: ${[...l.unknown].join(" · ") || l.lines[0]}`;
  if (l.status === "check") return `check number: ${l.near.map((n) => n.read).join(", ")}`;
  const name = l.item ?? `${l.code} (length not read)`;
  const subs = l.card ? l.card.use_on.map((s) => SUB_ICON[s] ?? s).join("  ") : "";
  return `${name}${subs ? "  ·  " + subs : ""}`;
}

/** Live label view: camera frames (glasses or laptop) -> boxes on each SFS label + registry card. No LLM, no storage. */
export default function LiveView() {
  const [source, setSource] = useState<"glasses" | "laptop">("laptop");
  const [res, setRes] = useState<Result | null>(null);
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [fps, setFps] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [aspect, setAspect] = useState(4 / 3);
  const videoRef = useRef<HTMLVideoElement>(null);
  const lastHit = useRef(0);
  const run = useRef(0);

  // glasses frames recent? start there
  useEffect(() => {
    getJSON("/api/live/glasses")
      .then((r: Result) => !r.waiting && r.frame_age_s != null && r.frame_age_s < 10 && setSource("glasses"))
      .catch(() => {});
  }, []);

  const accept = (r: Result) => {
    const now = performance.now();
    if (r.labels.length) lastHit.current = now;
    setRes((old) => (r.labels.length || !old || now - lastHit.current > HOLD_MS ? r : { ...r, labels: old.labels }));
  };

  useEffect(() => {
    const id = ++run.current;
    let stream: MediaStream | null = null;
    const times: number[] = [];
    const tick = () => {
      const t = performance.now();
      times.push(t);
      while (times.length && t - times[0] > 3000) times.shift();
      setFps(times.length / 3);
    };
    setRes(null);
    setErr(null);
    (async () => {
      if (source === "laptop") {
        try {
          stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false });
        } catch (e) {
          setErr("Camera blocked: allow camera access for this page, or switch to the glasses.");
          return;
        }
        const v = videoRef.current;
        if (run.current !== id || !v) {
          // switched source while the camera was starting
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        v.srcObject = stream;
        await v.play().catch(() => {});
        const canvas = document.createElement("canvas");
        while (run.current === id) {
          if (!v.videoWidth) {
            await new Promise((r) => setTimeout(r, 100));
            continue;
          }
          const s = Math.min(1, 960 / Math.max(v.videoWidth, v.videoHeight));
          canvas.width = Math.round(v.videoWidth * s);
          canvas.height = Math.round(v.videoHeight * s);
          setAspect(v.videoWidth / v.videoHeight);
          canvas.getContext("2d")!.drawImage(v, 0, 0, canvas.width, canvas.height);
          const blob: Blob | null = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.8));
          if (!blob) continue;
          const fd = new FormData();
          fd.append("image", blob, "frame.jpg");
          try {
            const r = await fetch("/api/live/scan", { method: "POST", body: fd });
            if (run.current !== id) break;
            if (r.ok) {
              accept(await r.json());
              tick();
            }
          } catch {
            await new Promise((r) => setTimeout(r, 800));
          }
        }
      } else {
        let lastN: number | undefined;
        while (run.current === id) {
          try {
            const r: Result = await getJSON("/api/live/glasses");
            if (run.current !== id) break;
            if (r.waiting) setErr("No live frames from the glasses yet: open the Helix app on the phone and start the camera preview.");
            else setErr(r.frame_age_s != null && r.frame_age_s > 5 ? `Glasses feed paused (last frame ${r.frame_age_s} s ago).` : null);
            if (r.frame_n != null && r.frame_n !== lastN) {
              lastN = r.frame_n;
              setFrameUrl(`/api/live/glasses.jpg?n=${r.frame_n}`);
              accept(r);
              tick();
            }
          } catch {
            /* server restarting */
          }
          await new Promise((r) => setTimeout(r, 120));
        }
      }
    })();
    return () => {
      run.current++;
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [source]);

  const labels = res?.labels ?? [];
  const cards = Object.values(
    labels.reduce<Record<string, Label>>((acc, l) => {
      const k = l.item ?? l.code ?? l.lines.join("|");
      if (!acc[k] || (l.status === "confirmed" && acc[k].status !== "confirmed")) acc[k] = l;
      return acc;
    }, {}),
  );

  return (
    <div className="grid lg:grid-cols-[minmax(0,1.6fr)_minmax(320px,1fr)] gap-4">
      <div className="rounded-2xl bg-zinc-900 p-3 text-white">
        <div className="flex items-center gap-2 mb-3">
          {(["glasses", "laptop"] as const).map((s) => (
            <button
              key={s}
              onClick={() => setSource(s)}
              className={`px-3 py-1.5 rounded-full text-sm ${source === s ? "bg-amber-400 text-zinc-900 font-semibold" : "bg-white/10 hover:bg-white/20"}`}
            >
              {s === "glasses" ? "👓 Glasses feed" : "💻 Laptop camera"}
            </button>
          ))}
          <span data-rate className="ml-auto text-[11px] text-white/60 tabular-nums">
            {fps ? `${fps.toFixed(1)} scans/s` : "starting…"}
            {res?.t_ocr_s != null ? ` · read ${Math.round(res.t_ocr_s * 1000)} ms` : ""}
          </span>
        </div>
        <div className="relative w-full overflow-hidden rounded-xl bg-black" style={{ aspectRatio: String(aspect) }}>
          {source === "laptop" ? (
            <video ref={videoRef} muted playsInline className="absolute inset-0 w-full h-full object-fill" />
          ) : (
            frameUrl && (
              <img
                src={frameUrl}
                className="absolute inset-0 w-full h-full object-fill"
                onLoad={(e) => setAspect(e.currentTarget.naturalWidth / e.currentTarget.naturalHeight)}
                alt="glasses live frame"
              />
            )
          )}
          {labels.map((l, i) => {
            const [x0, y0, x1, y1] = l.box;
            const c = COLOR[l.status];
            return (
              <div
                key={i}
                className="absolute transition-all duration-200 ease-out"
                style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
              >
                <div className="absolute -inset-1.5 rounded-lg border-[3px] live-box" style={{ borderColor: c, boxShadow: `0 0 18px ${c}88` }} />
                <div
                  className="absolute left-0 -top-8 whitespace-nowrap rounded-md px-2 py-1 text-[12px] font-semibold text-zinc-900 shadow-lg"
                  style={{ background: c }}
                >
                  {tagText(l)}
                </div>
              </div>
            );
          })}
          {err && <div className="absolute inset-x-3 bottom-3 rounded-lg bg-black/70 px-3 py-2 text-sm">{err}</div>}
          {!err && labels.length === 0 && res && (
            <div className="absolute inset-x-3 bottom-3 rounded-lg bg-black/50 px-3 py-2 text-xs text-white/70">
              Hold an SFS label (item code or Mat.-Nr.) in view, about 20–40 cm from the camera.
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-3 mt-2 text-[11px] text-white/60">
          <span><b style={{ color: COLOR.confirmed }}>■</b> confirmed in the registry</span>
          <span><b style={{ color: COLOR.family }}>■</b> product family read, length not</span>
          <span><b style={{ color: COLOR.check }}>■</b> number one digit off: check</span>
          <span><b style={{ color: COLOR.unknown }}>■</b> not an SFS registry entry</span>
        </div>
      </div>

      <div className="flex flex-col gap-3">
        {cards.length === 0 && (
          <div className="rounded-2xl border border-zinc-200 bg-white p-4 text-sm text-zinc-600">
            <div className="font-semibold text-zinc-800 mb-1">Live label view</div>
            Show an SFS box or label to the camera. Each printed item code or material number is read (open-weights OCR on this Mac),
            checked against the product registry, and explained here: what it is, which substrates it is documented for, and how to install it.
            Every value comes from an SFS document with its page; nothing is guessed from how the part looks.
          </div>
        )}
        {cards.map((l, i) => (
          <div key={i} className="rounded-2xl border bg-white p-4 shadow-sm fade-up" style={{ borderColor: COLOR[l.status] }}>
            <div className="flex items-start gap-2">
              <span className="mt-1 h-2.5 w-2.5 rounded-full shrink-0" style={{ background: COLOR[l.status] }} />
              <div className="min-w-0">
                <div className="font-semibold text-zinc-900">
                  {l.item ?? l.code ?? "Unknown label"}
                  {l.mat_no && <span className="ml-2 text-xs font-normal text-zinc-500">Mat.-Nr. {l.mat_no}</span>}
                </div>
                {l.card?.summary && <div className="text-sm text-zinc-700 mt-0.5">{l.card.summary}</div>}
              </div>
            </div>

            {l.status === "unknown" && (
              <div className="mt-2 text-sm text-red-700">
                Read “{l.lines.join(" / ")}”. This code or number is not in the SFS documents: do not use it on the basis of this label.
              </div>
            )}
            {l.near.map((n) => (
              <div key={n.read} className="mt-2 text-sm text-orange-700">
                Read {n.read}, not in the registry. Did you mean {n.candidates.map((c) => `${c.number} (${c.item})`).join(" or ")}? Hold the label closer.
              </div>
            ))}
            {l.status === "family" && <div className="mt-2 text-sm text-amber-700">Product family read; the length is not legible yet. Hold the label closer.</div>}

            {l.card && (
              <>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {l.card.use_on.map((s) => (
                    <span key={s} className="rounded-full bg-green-100 text-green-800 px-2.5 py-0.5 text-xs font-medium">✓ use on {SUB_ICON[s] ?? s}</span>
                  ))}
                  {l.card.not_documented_on.map((s) => (
                    <span key={s} className="rounded-full bg-red-50 text-red-700 px-2.5 py-0.5 text-xs font-medium">✗ not documented for {SUB_ICON[s] ?? s}</span>
                  ))}
                </div>
                {l.card.params.length > 0 && (
                  <table className="mt-3 w-full text-xs">
                    <tbody>
                      {l.card.params.map((p, j) => (
                        <tr key={j} className="border-t border-zinc-100">
                          <td className="py-1 pr-2 text-zinc-500 whitespace-nowrap">{p.label}</td>
                          <td className="py-1 text-zinc-800">{p.value}</td>
                          <td className="py-1 pl-2 text-zinc-400 text-right whitespace-nowrap">p.{p.src_page}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                <div className="mt-2 text-[11px] text-zinc-500">
                  {[l.card.material, l.card.coating, l.packing_unit ? `${l.packing_unit} pcs/box` : null, `${l.card.n_variants} lengths`]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
                <div className="mt-1 text-[11px] text-zinc-400">
                  Source: SFS product sheet {l.card.code}{l.item_src ? ` · item row p.${l.item_src.page}` : ""}
                </div>
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
