import { useState } from "react";

export type Param = { label: string; value: string; substrate: string; src_doc: string; src_page: number };
export type Card = {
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
export type ArLabel = {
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

export const AR_COLOR: Record<ArLabel["status"], string> = {
  confirmed: "#22c55e",
  family: "#f59e0b",
  check: "#f97316",
  unknown: "#ef4444",
};
export const SUB_ICON: Record<string, string> = { steel: "🔩 steel", timber: "🪵 timber", concrete: "🧱 concrete", aerated_concrete: "aerated concrete" };

function headline(l: ArLabel) {
  if (l.status === "unknown") return "Not an SFS product";
  if (l.status === "check") return `Check number ${l.near.map((n) => n.read).join(", ")}`;
  return l.item ?? `${l.code} (length not read)`;
}

/** The "AR" layer: a box on each label and, next to it, what the registry says about the product.
 *  Place inside a relative container whose size matches the image exactly (box values are 0..1 of the image). */
export function ArOverlay({ labels, scale = 1 }: { labels: ArLabel[]; scale?: number }) {
  return (
    <>
      {labels.map((l, i) => {
        const [x0, y0, x1, y1] = l.box;
        const c = AR_COLOR[l.status];
        const below = y1 < 0.62; // callout under the label, or above it when the label is low in the frame
        const right = x0 > 0.55; // keep the callout inside the frame
        const rpm = l.card?.params.filter((p) => p.label === "Screwdriver speed") ?? [];
        const other = l.card?.params.find((p) => p.label === "Impact tool" || p.label === "Pre-drill");
        return (
          <div key={i} className="pointer-events-none">
            <div
              className="absolute transition-all duration-200 ease-out"
              style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }}
            >
              <div className="absolute -inset-1.5 rounded-lg border-[3px] live-box" style={{ borderColor: c, boxShadow: `0 0 18px ${c}99` }} />
              {/* corner brackets: reads as "tracking" */}
              {["-left-3 -top-3 border-l-4 border-t-4", "-right-3 -top-3 border-r-4 border-t-4", "-left-3 -bottom-3 border-l-4 border-b-4", "-right-3 -bottom-3 border-r-4 border-b-4"].map((k) => (
                <div key={k} className={`absolute w-4 h-4 ${k}`} style={{ borderColor: c }} />
              ))}
            </div>
            <div
              className="absolute transition-all duration-200 ease-out fade-up"
              style={{
                ...(right ? { right: `${(1 - x1) * 100}%` } : { left: `${x0 * 100}%` }),
                ...(below ? { top: `calc(${y1 * 100}% + 14px)` } : { bottom: `calc(${(1 - y0) * 100}% + 14px)` }),
                transform: `scale(${scale})`,
                transformOrigin: `${right ? "right" : "left"} ${below ? "top" : "bottom"}`,
              }}
            >
              <div className="rounded-xl bg-zinc-950/85 backdrop-blur-md text-white shadow-2xl border-l-4 px-3 py-2 min-w-[220px] max-w-[340px]" style={{ borderColor: c }}>
                <div className="text-[13px] font-semibold whitespace-nowrap">
                  {headline(l)}
                  {l.mat_no && l.status === "confirmed" && <span className="ml-2 text-[11px] font-normal text-white/60">Mat.-Nr. {l.mat_no}</span>}
                </div>
                {l.status === "unknown" && <div className="text-[11px] text-red-300 mt-0.5">Not in the SFS documents: do not use on the basis of this label.</div>}
                {l.status === "check" && l.near[0] && (
                  <div className="text-[11px] text-orange-200 mt-0.5">
                    Did you mean {l.near[0].candidates.map((x) => `${x.number} (${x.item})`).join(" or ")}?
                  </div>
                )}
                {l.status === "family" && <div className="text-[11px] text-amber-200 mt-0.5">Length not read yet: hold the label closer.</div>}
                {l.card && l.status !== "check" && (
                  <>
                    <div className="flex flex-wrap gap-1 mt-1.5">
                      {l.card.use_on.map((s) => (
                        <span key={s} className="rounded-full bg-green-500/25 text-green-200 px-2 py-0.5 text-[11px]">✓ {SUB_ICON[s] ?? s}</span>
                      ))}
                      {l.card.not_documented_on.map((s) => (
                        <span key={s} className="rounded-full bg-red-500/20 text-red-200 px-2 py-0.5 text-[11px]">✗ {SUB_ICON[s] ?? s}</span>
                      ))}
                    </div>
                    {(rpm.length > 0 || other) && (
                      <div className="mt-1.5 text-[11px] text-white/80 space-y-0.5">
                        {rpm.map((p, j) => (
                          <div key={j}>⚙ {p.value} <span className="text-white/40">p.{p.src_page}</span></div>
                        ))}
                        {other && <div>⚠ {other.value} <span className="text-white/40">p.{other.src_page}</span></div>}
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </>
  );
}

/** A photo with the AR layer on top; click to open it full-screen with the same layer. */
export function ArImage({ src, labels, className = "max-h-72", scale = 0.8 }: { src: string; labels: ArLabel[]; className?: string; scale?: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <div className="flex justify-center bg-black/30">
        <div className="relative inline-block cursor-zoom-in" onClick={() => setOpen(true)} title="Open large">
          <img src={src} className={`block w-auto max-w-full ${className}`} alt="photo" />
          <ArOverlay labels={labels} scale={scale} />
        </div>
      </div>
      {open && (
        <div className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex items-center justify-center p-6 cursor-zoom-out" onClick={() => setOpen(false)}>
          <div className="relative inline-block">
            <img src={src} className="block max-w-[92vw] max-h-[86vh] rounded-xl" alt="photo" />
            <ArOverlay labels={labels} />
          </div>
          <div className="absolute top-4 right-6 text-white/70 text-sm">click anywhere to close</div>
        </div>
      )}
    </>
  );
}
