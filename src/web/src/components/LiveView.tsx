import { useEffect, useRef, useState } from "react";
import { getJSON } from "../api";
import { AR_COLOR, ArLabel, ArOverlay, SUB_ICON } from "./ArOverlay";

type Label = ArLabel;
type Result = { labels: Label[]; faces?: number[][]; t_ocr_s?: number; t_total_s?: number; frame_n?: number; frame_age_s?: number; waiting?: boolean };

const COLOR = AR_COLOR;
const HOLD_MS = 1200; // keep the last boxes this long when a frame reads nothing (motion blur), so they do not flicker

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

  const [faces, setFaces] = useState<number[][]>([]);
  const lastFace = useRef(0);
  const accept = (r: Result) => {
    const now = performance.now();
    if (r.faces?.length) {
      lastFace.current = now;
      setFaces(r.faces);
    } else if (now - lastFace.current > 1500) setFaces([]);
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
          {source === "laptop" &&
            faces.map((b, i) => (
              <div
                key={`f${i}`}
                className="absolute rounded-[40%] transition-all duration-300 ease-out"
                style={{
                  left: `${b[0] * 100 - 4}%`,
                  top: `${b[1] * 100 - 4}%`,
                  width: `${(b[2] - b[0]) * 100 + 8}%`,
                  height: `${(b[3] - b[1]) * 100 + 8}%`,
                  backdropFilter: "blur(28px)",
                  WebkitBackdropFilter: "blur(28px)",
                  background: "rgba(120,120,130,.35)",
                }}
              />
            ))}
          <ArOverlay labels={labels} />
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
          <span className="ml-auto">🙂 faces are blurred</span>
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
