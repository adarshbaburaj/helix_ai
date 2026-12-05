import { useEffect, useRef, useState } from "react";
import { AskResult, getJSON } from "../api";
import SourceViewer, { SourceRef } from "./SourceViewer";
import VizPanel from "./Viz";
import { BuildupExplorer, InstallCard, PhotoLabel } from "./ChatVisuals";
import { SpeakingEq, useRecorder, VoiceOrb, Waveform } from "./Voice";
import { TopBar, userName } from "./Shell";
import { DocumentTravel } from "./Thinking";

type Msg = {
  id: number;
  role: "user" | "assistant";
  text?: string;
  photo?: string;
  voice?: boolean;
  capture?: any;
  res?: AskResult;
  turn?: any;
  stage?: string;
  error?: string;
  voiceUrl?: string | null;
  ms?: number;
};

// approximate stages in the real order (registry < 0.03 s, retrieval ~2-4 s, then Apertus writes; checks take 0.02 s)
const STAGES_AUDIO = ["Transcribing", "Checking the registry", "Searching the documents", "Apertus is writing the answer"];
const STAGES_TEXT = ["Checking the registry", "Searching the documents", "Apertus is writing the answer"];
// sample questions come from docs/examples/demo_questions.json + the SFS practice set (GET /api/field/samples)

const pathBadge = (r?: AskResult) => {
  if (!r) return null;
  const m = r.route?.model || "";
  if ((r as any).memory?.id) return { t: "team memory", c: "bg-emerald-400/20 text-emerald-200" };
  if (r.verify?.deferred) return { t: "deferred", c: "bg-red-400/20 text-red-200" };
  if (m === "template") return { t: "registry template", c: "bg-emerald-400/20 text-emerald-200" };
  if (m.includes("70b")) return { t: "Apertus 70B", c: "bg-violet-400/20 text-violet-200" };
  if (m.includes("8b")) return { t: "Apertus 8B", c: "bg-sky-400/20 text-sky-200" };
  return { t: m || "engine", c: "bg-white/10 text-white/70" };
};
const CONF: Record<string, string> = { high: "bg-emerald-400/20 text-emerald-200", medium: "bg-amber-400/20 text-amber-200", low: "bg-red-400/20 text-red-200" };

let _id = 1;

const STORE = "helix-chat";

export default function ChatHome({ nav, onNav, live, active = true }: { nav: string[]; onNav: (t: string) => void; live: boolean; active?: boolean }) {
  // conversation survives tab switches (component stays mounted) and page reloads (sessionStorage)
  const [msgs, setMsgs] = useState<Msg[]>(() => {
    try {
      const saved: Msg[] = JSON.parse(sessionStorage.getItem(STORE) || "[]");
      _id = Math.max(_id, ...saved.map((m) => m.id + 1), 1);
      return saved.filter((m) => m.role === "user" || m.res || m.error); // drop answers that were still pending
    } catch {
      return [];
    }
  });
  // photos whose file is gone (deleted on the server) would show as broken images: drop them from the chat
  useEffect(() => {
    const urls = [...new Set(msgs.map((m) => m.capture?.image_url).filter(Boolean))] as string[];
    Promise.all(urls.map((u) => fetch(u, { cache: "no-store" }).then((r) => (r.status === 404 ? u : null)).catch(() => null))).then((gone) => {
      const dead = new Set(gone.filter(Boolean));
      if (dead.size) setMsgs((ms) => ms.filter((m) => !(m.capture?.image_url && dead.has(m.capture.image_url))));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    try {
      // object URLs of local photos do not survive a reload; the server copy (capture.image_url) does
      sessionStorage.setItem(STORE, JSON.stringify(msgs.slice(-60).map((m) => ({ ...m, photo: undefined }))));
    } catch {
      /* storage full: keep the in-memory conversation */
    }
  }, [msgs]);
  const [q, setQ] = useState("");
  const [lang, setLangRaw] = useState(() => localStorage.getItem("helix-lang") || "");
  const setLang = (l: string) => {
    setLangRaw(l);
    localStorage.setItem("helix-lang", l);
  };
  const [speakOn, setSpeakOnRaw] = useState(() => localStorage.getItem("helix-speak-auto") === "1"); // default: silent, press listen to hear an answer
  const setSpeakOn = (v: boolean) => {
    setSpeakOnRaw(v);
    localStorage.setItem("helix-speak-auto", v ? "1" : "0");
    if (!v) audioRef.current?.pause();
  };
  const [busy, setBusy] = useState(false);
  const [project, setProject] = useState<any>(null);
  const [lastCap, setLastCap] = useState<any>(null);
  const [src, setSrc] = useState<{ refs: SourceRef[]; active: number } | null>(null);
  const [speaking, setSpeaking] = useState<number | null>(null);
  const [stage, setStage] = useState(0);
  const [pendingImg, setPendingImg] = useState<File | null>(null);
  const [samples, setSamples] = useState<{ q: string; source: string; lang?: string }[]>([]);
  const [sugg, setSugg] = useState<any[]>([]);
  const [sel, setSel] = useState(-1);
  const [focus, setFocus] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => {
      if (q.trim().length < 4) return setSugg([]);
      getJSON(`/api/field/suggest?q=${encodeURIComponent(q)}`)
        .then((r) => {
          setSugg(r);
          setSel(-1);
        })
        .catch(() => setSugg([]));
    }, 220);
    return () => clearTimeout(t);
  }, [q]);
  const [moreSamples, setMoreSamples] = useState(false);
  const [clips, setClips] = useState<Record<string, string>>({});
  const [frame, setFrame] = useState<{ ts: number; n: number } | null>(null);
  const [glassesPending, setGlassesPending] = useState<number | null>(null);
  const glassesPhoto = async () => {
    setGlassesPending(Date.now());
    await fetch("/api/glasses/command", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ kind: "photo" }) }).catch(() => setGlassesPending(null));
  };
  useEffect(() => {
    if (!glassesPending) return;
    const t = setTimeout(() => setGlassesPending(null), 45000);
    return () => clearTimeout(t);
  }, [glassesPending]);
  const [now, setNow] = useState(Date.now() / 1000);
  const fileRef = useRef<HTMLInputElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const rec = useRecorder((blob) => send({ audio: blob }));

  useEffect(() => {
    getJSON("/api/field/samples").then(setSamples).catch(() => setSamples([]));
    getJSON("/api/field/clips").then(setClips).catch(() => setClips({}));
  }, []);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(t);
  }, []);
  const useGlassesView = async () => {
    const r = await fetch(`/api/glasses/frame.jpg?n=${frame?.n ?? 0}`, { cache: "no-store" });
    if (!r.ok) return;
    const fd = new FormData();
    fd.append("image", await r.blob(), "glasses.jpg");
    fd.append("source", "glasses");
    await fetch("/api/field/capture", { method: "POST", body: fd });
  };
  const loadProject = () => getJSON("/api/field/project").then(setProject).catch(() => {});
  useEffect(() => {
    loadProject();
    const h = (e: any) => {
      const m = e.detail;
      if (m?.type === "frame") return setFrame({ ts: m.ts, n: m.n });
      if (m?.type === "field_capture" || m?.type === "field") loadProject();
      // photos and questions from the glasses (or the phone page) appear in this conversation as they happen
      if (m?.type === "field_capture" && m.source && m.source !== "dashboard") {
        setGlassesPending(null);
        setLastCap(m.capture);
        setMsgs((ms) => [...ms, { id: _id++, role: "user", capture: m.capture, text: "📷 photo from the glasses" }]);
      }
      if (m?.type === "field" && m.source && m.source !== "dashboard") {
        setMsgs((ms) => [
          ...ms,
          { id: _id++, role: "user", text: `${m.source === "glasses" ? "👓 " : ""}${m.question}`, voice: !!m.transcript, capture: m.capture || undefined },
          { id: _id++, role: "assistant", res: m.result, turn: m },
        ]);
      }
    };
    window.addEventListener("helix-ws", h);
    return () => window.removeEventListener("helix-ws", h);
  }, []);
  // deep link: /?q=... asks on load (bookmarkable demo questions)
  useEffect(() => {
    const qq = new URLSearchParams(location.search).get("q");
    if (qq) send({ text: qq });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs, busy]);
  useEffect(() => {
    if (!busy) return;
    setStage(0);
    const t = setInterval(() => setStage((s) => s + 1), 2000);
    return () => clearInterval(t);
  }, [busy]);
  // space bar = push to talk (when not typing)
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      const el = e.target as HTMLInputElement;
      const typing = (el?.tagName === "INPUT" || el?.tagName === "TEXTAREA") && !!el.value; // space in an empty box = talk
      if (!active) return; // the chat is hidden on other tabs: space must not start dictation there
      if (e.code === "Space" && !e.repeat && !typing && el?.tagName !== "SELECT" && !rec.recording && !rec.arming) {
        e.preventDefault();
        talk();
      }
    };
    const up = (e: KeyboardEvent) => {
      if (e.code === "Space" && (rec.recording || rec.arming)) {
        e.preventDefault();
        rec.stop();
      }
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, [rec.recording, rec.arming, busy, active]);

  const zone = project?.project?.zones?.find((z: any) => z.id === project?.project?.active_zone);
  const setZone = async (id: string) => {
    await fetch("/api/field/zone", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ zone: id }) });
    loadProject();
  };

  const talk = () => {
    const a = audioRef.current;
    if (a && !a.paused) {
      a.pause();
      setSpeaking(null);
      setTimeout(() => rec.start(), 200); // let the speaker go quiet before the mic opens
    } else rec.start();
  };
  const play = (id: number, url: string) => {
    audioRef.current?.pause();
    const a = new Audio(url);
    audioRef.current = a;
    setSpeaking(id);
    a.onended = () => setSpeaking(null);
    a.play().catch(() => setSpeaking(null));
  };

  const send = async ({ text, audio }: { text?: string; audio?: Blob }) => {
    const img = pendingImg;
    const question = (text ?? q).trim();
    if (!question && !audio && !img) return;
    const uid = _id++;
    const aid = _id++;
    setMsgs((m) => [
      ...m,
      { id: uid, role: "user", text: question || (audio ? "" : "What is this product?"), voice: !!audio, photo: img ? URL.createObjectURL(img) : undefined },
      { id: aid, role: "assistant" },
    ]);
    setQ("");
    setPendingImg(null);
    setBusy(true);
    const t0 = performance.now();
    try {
      const fd = new FormData();
      if (question) fd.append("text", question);
      else if (!audio) fd.append("text", lang === "de" ? "Was ist das für ein Produkt?" : "What is this product?");
      if (audio) fd.append("audio", audio, audio.type.includes("mp4") ? "question.m4a" : "question.webm");
      if (img) fd.append("image", img);
      if (lang) fd.append("lang", lang);
      fd.append("source", "dashboard");
      fd.append("user", userName() || "anonymous");
      fd.append("speak", speakOn ? "true" : "false");
      const r = await fetch("/api/field/turn", { method: "POST", body: fd });
      if (!r.ok) {
        const t = await r.text();
        const detail = (() => {
          try {
            return JSON.parse(t).detail;
          } catch {
            return t;
          }
        })();
        throw new Error(/no speech heard|no question/.test(detail) ? "I didn't catch that. Hold space (or the mic) and speak, then release." : `${r.status} ${detail}`);
      }
      const j = await r.json();
      const ms = performance.now() - t0;
      if (j.capture) setLastCap(j.capture);
      setMsgs((m) =>
        m.map((x) =>
          x.id === uid ? { ...x, text: j.question || x.text, capture: j.capture } : x.id === aid ? { ...x, res: j.result, turn: j, ms } : x,
        ),
      );
      loadProject();
      if (speakOn)
      fetch(`/api/field/voice/${j.turn_id}`)
        .then((v) => (v.ok ? v.json() : null))
        .then((v) => {
          if (v?.voice_url) {
            setMsgs((m) => m.map((x) => (x.id === aid ? { ...x, voiceUrl: v.voice_url } : x)));
            play(aid, v.voice_url);
          }
        })
        .catch(() => {});
    } catch (e: any) {
      setMsgs((m) => m.map((x) => (x.id === aid ? { ...x, error: String(e?.message || e) } : x)));
    } finally {
      setBusy(false);
    }
  };

  const listen = async (m: Msg) => {
    if (!m.res) return;
    setSpeaking(m.id);
    try {
      const r = await fetch("/api/field/speak", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text: m.res.voice || m.res.answer, lang: m.res.lang }) });
      const j = await r.json();
      if (j.voice_url) {
        setMsgs((ms) => ms.map((x) => (x.id === m.id ? { ...x, voiceUrl: j.voice_url } : x)));
        play(m.id, j.voice_url);
      } else setSpeaking(null);
    } catch {
      setSpeaking(null);
    }
  };
  // read a photo's product description aloud (Swiss German unless English is selected)
  const listenPhoto = async (m: Msg) => {
    const sp = m.capture?.spoken;
    const text = lang === "en" ? sp?.en : sp?.gsw;
    if (!text) return;
    setSpeaking(m.id);
    try {
      const r = await fetch("/api/field/speak", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text, lang: lang === "en" ? "en" : "de" }) });
      const j = await r.json();
      if (j.voice_url) play(m.id, j.voice_url);
      else setSpeaking(null);
    } catch {
      setSpeaking(null);
    }
  };
  const openSrc = (refs: SourceRef[], i = 0) => setSrc({ refs, active: i });
  const citeRefs = (r: AskResult): SourceRef[] => r.citations.filter((c) => c.page).map((c) => ({ doc_id: c.doc_id, page: c.page as number, quote: c.quote, label: c.citation }));
  const stages = rec.recording ? [] : msgs.at(-2)?.voice ? STAGES_AUDIO : STAGES_TEXT;

  return (
    <div className="chat-bg h-screen w-full overflow-hidden text-white flex flex-col">
      <TopBar
        nav={nav}
        current="Chat"
        onNav={onNav}
        live={live}
        extra={
          <>
            <select value={lang} onChange={(e) => setLang(e.target.value)} className="glass rounded-full px-3 py-1.5 text-xs text-white bg-transparent" title="language of the answer and of speech recognition">
              <option className="text-zinc-900" value="">🌐 Auto (English / Schweizerdeutsch)</option>
              <option className="text-zinc-900" value="en">English</option>
              <option className="text-zinc-900" value="de">Schweizerdeutsch / Deutsch</option>
            </select>
            <button onClick={() => setSpeakOn(!speakOn)} className={`glass rounded-full px-3 py-1.5 text-xs whitespace-nowrap ${speakOn ? "text-amber-200" : "text-white/55"}`} title="read answers aloud automatically">
              {speakOn ? "🔊 auto-read on" : "🔇 auto-read off"}
            </button>
          </>
        }
      />

      <div className="flex-1 grid grid-cols-[360px_1fr] gap-6 px-6 pb-6 min-h-0">
        {/* left: context cards */}
        <div className="flex flex-col gap-4 overflow-y-auto thin-scroll pr-1">
          <div className="glass rounded-[28px] p-5">
            <div className="flex items-center gap-2 text-sm text-white/90 mb-1">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M3 21h18M5 21V8l7-5 7 5v13M9 21v-6h6v6" />
              </svg>
              {project?.project?.name ?? "Project"}
            </div>
            <div className="text-[11px] text-white/50 mb-3">{project?.project?.demo ? "Fictional demo roof, not a real building" : ""}</div>
            <div className="grid grid-cols-2 gap-2">
              {(project?.project?.zones || []).map((z: any) => (
                <button key={z.id} onClick={() => setZone(z.id)} className={`text-left rounded-2xl p-3 border transition ${z.id === zone?.id ? "bg-white/15 border-white/30" : "bg-white/5 border-white/10 hover:bg-white/10"}`}>
                  <div className="text-xs text-white/60">{z.name}</div>
                  <div className="text-lg font-semibold">{z.buildup_mm} mm</div>
                  <div className="text-[11px] text-white/60">
                    {z.substrate} · {z.membrane}
                  </div>
                </button>
              ))}
            </div>
            <div className="text-[11px] text-white/45 mt-3">"which / fits / here" questions use the active zone; the answer says so.</div>
          </div>

          {frame && (
            <div className="glass rounded-[28px] p-3">
              <div className="text-xs px-2 pb-2 flex items-center gap-2">
                <span className={now - frame.ts < 3 ? "text-emerald-300" : "text-white/50"}>● {now - frame.ts < 3 ? "glasses live" : `glasses: last frame ${Math.round(now - frame.ts)} s ago`}</span>
              </div>
              <img src={`/api/glasses/frame.jpg?n=${frame.n}`} className="w-full rounded-2xl bg-black" alt="live view from the glasses" />
              <button onClick={useGlassesView} className="mt-2 w-full text-sm py-2 rounded-xl bg-white/10 hover:bg-white/20 border border-white/10">
                📷 use this view (read the label)
              </button>
            </div>
          )}
          {lastCap?.image_url && (
            <div className="glass rounded-[28px] p-3">
              <div className="text-xs text-white/60 px-2 pb-2">Last photo</div>
              <PhotoLabel capture={lastCap} />
            </div>
          )}

          <div className="glass rounded-[28px] p-3">
            <BuildupExplorer substrate={zone?.substrate === "steel" ? "steel" : zone?.substrate || "concrete"} buildup={zone?.buildup_mm || 200} onOpen={(s) => openSrc([s])} />
          </div>

          <div className="glass rounded-[28px] p-4">
            <div className="text-xs text-white/60 mb-2 flex justify-between">
              <span>Try</span>
              <span className="text-white/40">from the demo list + SFS practice set</span>
            </div>
            <div className="flex flex-col gap-1.5">
              {(moreSamples ? samples : samples.filter((x) => x.source === "demo").slice(0, 6)).map((e) => (
                <button key={e.q} onClick={() => send({ text: e.q })} className="text-left text-sm px-3 py-2 rounded-xl bg-white/5 hover:bg-white/12 border border-white/10 disabled:opacity-40">
                  {e.q}
                  {e.source !== "demo" && <span className="ml-2 text-[10px] text-white/40">practice set</span>}
                </button>
              ))}
              {samples.length > 6 && (
                <button onClick={() => setMoreSamples(!moreSamples)} className="text-xs text-white/55 hover:text-white mt-1">
                  {moreSamples ? "show fewer" : `show all ${samples.length}`}
                </button>
              )}
            </div>
          </div>
        </div>

        {/* right: conversation */}
        <div className="relative flex flex-col min-h-0">
          <div className="flex-1 overflow-y-auto thin-scroll px-2">
            <div className="max-w-3xl mx-auto flex flex-col gap-5 py-4">
              {msgs.length > 0 && (
                <div className="flex justify-end -mb-2">
                  <button onClick={() => setMsgs([])} className="text-[11px] text-white/45 hover:text-white glass rounded-full px-3 py-1" title="start a new conversation (answers stay in the team memory)">
                    + new conversation
                  </button>
                </div>
              )}
              {msgs.length === 0 && (
                <div className="text-center mt-24 fade-up">
                  <div className="text-3xl font-semibold mb-2">What are you working on?</div>
                  <div className="text-white/65">Ask by voice or text, or add a photo of a label. Every number is checked against the SFS documents.</div>
                  <div className="text-white/45 text-sm mt-2">Hold the space bar to talk.</div>
                </div>
              )}
              {msgs.map((m) => (m.role === "user" ? <UserBubble key={m.id} m={m} onRemove={() => setMsgs((ms) => ms.filter((x) => x.id !== m.id))} onListen={() => listenPhoto(m)} speaking={speaking === m.id} /> : <AssistantBubble key={m.id} m={m} speaking={speaking === m.id} stage={stages[Math.min(stage, stages.length - 1)]} onPlay={() => (m.voiceUrl ? play(m.id, m.voiceUrl) : listen(m))} onSources={(i) => m.res && openSrc(citeRefs(m.res), i)} onOpen={(s) => openSrc([s])} onAsk={(t) => send({ text: t })} clips={clips} />))}
              <div ref={endRef} className="h-40" />
            </div>
          </div>

          {/* floating voice orb while recording */}
          {(rec.recording || rec.arming) && (
            <div className="absolute inset-x-0 bottom-36 flex justify-center fade-up">
              <VoiceOrb analyser={rec.analyser} label={rec.arming ? "Starting microphone…" : "Listening… release space (or tap the mic) to send"} />
            </div>
          )}
          {rec.error && !rec.recording && (
            <div className="absolute inset-x-0 bottom-32 flex justify-center fade-up">
              <div className="glass rounded-2xl px-5 py-3 text-red-200 text-sm">🎙 {rec.error}</div>
            </div>
          )}

          {/* composer */}
          <div className="absolute bottom-0 inset-x-0 pb-2">
            <div className="max-w-3xl mx-auto">
              {focus && sugg.length > 0 && !rec.recording && (
                <div className="glass rounded-3xl p-2 mb-2 fade-up">
                  {sugg.map((x, k) => (
                    <button
                      key={x.q}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        setSugg([]);
                        send({ text: x.q });
                      }}
                      className={`w-full text-left px-3 py-2 rounded-2xl flex items-start gap-3 ${k === sel ? "bg-white/15" : "hover:bg-white/10"}`}
                    >
                      <span className={`mt-0.5 text-[10px] px-2 py-0.5 rounded-full shrink-0 ${x.kind === "memory" ? "bg-emerald-400/20 text-emerald-200" : "bg-white/10 text-white/60"}`}>
                        {x.kind === "memory" ? "⚡ instant" : x.source === "demo" ? "demo" : "sample"}
                      </span>
                      <span className="flex-1">
                        <span className="text-sm">{x.q}</span>
                        {x.preview && <span className="block text-[11px] text-white/45 truncate">{x.preview}</span>}
                      </span>
                    </button>
                  ))}
                  <div className="text-[10px] text-white/35 px-3 pt-1">↑↓ choose · Enter ask · Tab edit · ⚡ = answered before, verified, no LLM call</div>
                </div>
              )}
              {pendingImg && (
                <div className="mb-2 flex items-center gap-2">
                  <img src={URL.createObjectURL(pendingImg)} className="h-14 w-14 object-cover rounded-xl border border-white/20" alt="" />
                  <span className="text-xs text-white/70">photo attached · ask a question or just send</span>
                  <button className="text-xs text-white/50 hover:text-white" onClick={() => setPendingImg(null)}>
                    remove
                  </button>
                </div>
              )}
              <form
                className={`glass rounded-full flex items-center gap-2 pl-6 pr-2 py-2 transition-all ${rec.recording ? "ring-2 ring-amber-300/60 shadow-[0_0_40px_rgba(251,191,36,.35)]" : ""}`}
                onSubmit={(e) => {
                  e.preventDefault();
                  send({});
                }}
              >
                {rec.recording ? (
                  <div className="flex-1 flex items-center gap-3">
                    <span className="w-2 h-2 rounded-full bg-red-400 animate-pulse" />
                    <div className="flex-1">
                      <Waveform analyser={rec.analyser} />
                    </div>
                    <button type="button" onClick={rec.cancel} className="text-xs text-white/60 hover:text-white px-2">
                      cancel
                    </button>
                  </div>
                ) : (
                  <input
                    value={q}
                    onChange={(e) => setQ(e.target.value)}
                    onFocus={() => setFocus(true)}
                    onBlur={() => setTimeout(() => setFocus(false), 150)}
                    onKeyDown={(e) => {
                      if (!sugg.length) return;
                      if (e.key === "ArrowDown") (e.preventDefault(), setSel((x) => Math.min(sugg.length - 1, x + 1)));
                      else if (e.key === "ArrowUp") (e.preventDefault(), setSel((x) => Math.max(-1, x - 1)));
                      else if (e.key === "Tab" && sel >= 0) (e.preventDefault(), setQ(sugg[sel].q));
                      else if (e.key === "Enter" && sel >= 0) {
                        e.preventDefault();
                        const t = sugg[sel].q;
                        setSugg([]);
                        send({ text: t });
                      } else if (e.key === "Escape") setSugg([]);
                    }}
                    placeholder="Message Helix"
                    className="flex-1 bg-transparent outline-none text-lg placeholder:text-white/45 py-2"
                  />
                )}
                <input
                  ref={fileRef}
                  type="file"
                  accept="image/*"
                  capture="environment"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) setPendingImg(f);
                    e.target.value = "";
                  }}
                />
                {!rec.recording && (
                  <button
                    type="button"
                    onClick={() => setSpeakOn(!speakOn)}
                    className={`h-11 px-3 rounded-full flex items-center gap-1.5 text-xs ${speakOn ? "bg-amber-300/20 text-amber-200" : "text-white/55 hover:bg-white/10"}`}
                    title={speakOn ? "answers are read aloud: click to switch off" : "answers are silent: click to read them aloud"}
                  >
                    {speakOn ? (
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M11 5 6 9H2v6h4l5 4zM15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14" />
                      </svg>
                    ) : (
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M11 5 6 9H2v6h4l5 4zM22 9l-6 6M16 9l6 6" />
                      </svg>
                    )}
                    {speakOn ? "read aloud" : "silent"}
                  </button>
                )}
                {!rec.recording && (
                  <button
                    type="button"
                    onClick={glassesPhoto}
                    className={`h-11 px-3 rounded-full flex items-center gap-1.5 text-xs ${glassesPending ? "bg-sky-300/20 text-sky-100 animate-pulse" : "text-white/70 hover:bg-white/10"}`}
                    title="take a photo with the glasses camera (our app), it appears here"
                  >
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M4 8h3l2-3h6l2 3h3v11H4z" />
                      <circle cx="12" cy="13" r="3.5" />
                    </svg>
                    glasses photo
                  </button>
                )}
                {!rec.recording && (
                  <button type="button" onClick={() => fileRef.current?.click()} className="w-11 h-11 rounded-full hover:bg-white/10 flex items-center justify-center" title="add a photo of a label">
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M12 5v14M5 12h14" />
                    </svg>
                  </button>
                )}
                {q.trim() && !rec.recording ? (
                  <button className="w-11 h-11 rounded-full bg-white text-zinc-900 flex items-center justify-center" title="send">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
                      <path d="M5 12h14M13 6l6 6-6 6" />
                    </svg>
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => (rec.recording ? rec.stop() : talk())}
                    className={`relative w-11 h-11 rounded-full flex items-center justify-center disabled:opacity-40 ${rec.recording ? "bg-amber-300 text-zinc-900" : "hover:bg-white/10"}`}
                    title={rec.recording ? "send" : "talk (or hold space)"}
                  >
                    {rec.recording && <span className="absolute inset-0 rounded-full ripple bg-amber-300/50" />}
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <rect x="9" y="3" width="6" height="11" rx="3" />
                      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
                    </svg>
                  </button>
                )}
              </form>
              {glassesPending && (
                <div className="text-center text-xs text-sky-100 mt-2 animate-pulse">📷 taking a photo with the glasses… (first time: the app starts the camera, ~10 s)</div>
              )}
              <div className="text-center text-xs text-white/50 mt-2">
                {rec.error ? `Microphone: ${rec.error}` : "Answers come from Apertus and the SFS documents, checked by code. Verify with SFS technical support."}
              </div>
            </div>
          </div>
        </div>
      </div>

      {(rec.recording || rec.arming) && (
        <div className="pointer-events-none fixed inset-0 z-40" style={{ boxShadow: "inset 0 0 120px 20px rgba(251,191,36,.35)", animation: "floaty 2.4s ease-in-out infinite" }}>
          <div className="absolute top-24 inset-x-0 flex justify-center">
            <div className="glass rounded-full px-5 py-2 text-amber-100 text-sm flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-red-400 animate-pulse" /> {rec.arming ? "starting microphone" : "voice dictation active"}
            </div>
          </div>
        </div>
      )}
      {src && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-sm flex items-center justify-center p-6" onClick={() => setSrc(null)}>
          <div className="bg-white text-zinc-900 rounded-2xl w-full max-w-4xl h-[85vh] overflow-hidden shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <SourceViewer refs={src.refs} active={src.active} setActive={(i) => setSrc({ ...src, active: i })} />
          </div>
        </div>
      )}
    </div>
  );
}

function UserBubble({ m, onRemove, onListen, speaking }: { m: Msg; onRemove: () => void; onListen: () => void; speaking: boolean }) {
  const hasPhoto = !!(m.capture || m.photo);
  return (
    <div className="group relative flex flex-col items-end gap-2 fade-up">
      {hasPhoto && (
        <button
          onClick={onRemove}
          title="Remove this photo from the chat"
          className="absolute top-2 right-2 z-20 w-7 h-7 rounded-full bg-black/60 text-white/80 hover:bg-red-500 hover:text-white text-sm opacity-0 group-hover:opacity-100 transition"
        >
          ✕
        </button>
      )}
      {m.photo && !m.capture && <img src={m.photo} className="w-32 h-32 object-cover rounded-3xl border border-white/20" alt="" />}
      {m.capture && (
        <div className="w-full max-w-[680px]">
          <PhotoLabel capture={m.capture} big />
          {m.capture.spoken?.gsw && (
            <div className="mt-2 flex items-start gap-2 text-[13px] text-white/75">
              <button onClick={onListen} className={`shrink-0 glass rounded-full px-3 py-1 text-xs ${speaking ? "text-amber-200" : ""}`} title="read the product description aloud">
                {speaking ? "🔊 speaking…" : "🔊 listen"}
              </button>
              <span className="italic leading-snug">{m.capture.spoken.gsw}</span>
            </div>
          )}
        </div>
      )}
      {(m.text || m.voice) && (
        <div className="glass-soft bg-white/15 rounded-[26px] px-5 py-3 max-w-[80%] text-[17px] leading-snug">
          {m.voice && <span className="text-amber-200 mr-2">🎙</span>}
          {m.text || <span className="text-white/60">transcribing…</span>}
        </div>
      )}
    </div>
  );
}

function AssistantBubble({ m, speaking, stage, onPlay, onSources, onOpen, onAsk, clips }: { m: Msg; speaking: boolean; stage?: string; onPlay: () => void; onSources: (i: number) => void; onOpen: (s: SourceRef) => void; onAsk: (t: string) => void; clips: Record<string, string> }) {
  const [showViz, setShowViz] = useState(true);
  const r = m.res;
  if (m.error) return <div className="glass rounded-[26px] px-5 py-4 max-w-[85%] text-amber-100 fade-up">{m.error.startsWith("I didn't") ? m.error : `Something went wrong: ${m.error}`}</div>;
  if (!r)
    return (
      <div className="glass rounded-[26px] px-5 py-4 max-w-[85%] flex items-center gap-3 fade-up">
        <span className="relative flex w-3 h-3">
          <span className="absolute inline-flex w-full h-full rounded-full bg-amber-300 opacity-70 animate-ping" />
          <span className="relative inline-flex w-3 h-3 rounded-full bg-amber-300" />
        </span>
        <div className="flex-1">
          <span className="text-white/80">{stage ?? "Thinking"}…</span>
          <DocumentTravel stage={stage} />
        </div>
      </div>
    );
  const b = pathBadge(r);
  const codes: string[] = r.route?.entities?.codes || [];
  const intent = r.route?.intent;
  const showInstall = codes.length > 0 && ["install", "predrill", "open_question", "not_intended", "lookup"].includes(intent) && /drehzahl|rpm|speed|setz|install|drill|bohr|tool|gerät|timber|holz|steel|stahl/i.test(r.question + " " + r.answer);
  const showBuildup = intent === "select" || !!m.turn?.zone_context;
  const hasViz = r.viz && r.viz.type && r.viz.type !== "none" && r.viz_data && !r.viz_data.error;
  const sub = m.turn?.zone?.substrate;
  return (
    <div className="flex flex-col gap-3 max-w-[92%] fade-up">
      <div className="glass rounded-[26px] px-6 py-5">
        {m.turn?.zone_context && <div className="text-[11px] text-amber-200/90 mb-2">using {m.turn.zone?.name}: {m.turn.zone?.label}</div>}
        <div className="text-[17px] leading-relaxed whitespace-pre-line">{r.answer}</div>
        <MemoryBadge mem={(r as any).memory} />
        {r.follow_up_question && (
          <button onClick={() => onAsk(r.follow_up_question!)} className="mt-3 text-sm text-amber-200 hover:text-amber-100">
            ↳ {r.follow_up_question}
          </button>
        )}
        <div className="flex flex-wrap items-center gap-2 mt-4">
          {b && <span className={`text-[11px] px-2 py-0.5 rounded-full ${b.c}`}>{b.t}</span>}
          <span className={`text-[11px] px-2 py-0.5 rounded-full ${CONF[r.confidence] || ""}`}>{r.confidence_label || r.confidence}</span>
          {m.ms != null && <span className="text-[11px] text-white/45">{(m.ms / 1000).toFixed(1)} s</span>}
          {m.turn?.transcript?.engine && <span className="text-[11px] text-white/45">voice: {m.turn.transcript.engine}</span>}
          <button onClick={onPlay} className="text-[11px] px-2 py-0.5 rounded-full bg-white/10 hover:bg-white/20 flex items-center gap-1.5" title="read this answer aloud">
            {speaking ? <SpeakingEq /> : m.voiceUrl ? "▶" : "🔊"} {speaking ? "speaking" : m.voiceUrl ? "replay" : "listen"}
          </button>
        </div>
        {r.citations.length > 0 && (
          <div className="flex flex-wrap gap-2 mt-3">
            {r.citations.map((c, i) => (
              <button key={c.citation + i} onClick={() => onSources(i)} className="text-xs px-3 py-1 rounded-full bg-white/10 hover:bg-white/20 border border-white/10 text-white/85" title={c.quote || ""}>
                {c.doc_title}
                {c.page ? ` · p. ${c.page}` : ""}
              </button>
            ))}
          </div>
        )}
      </div>
      {showBuildup && m.turn?.zone?.id && clips[m.turn.zone.id] && (
        <div className="rounded-2xl overflow-hidden glass-soft">
          <div className="px-4 pt-3 text-xs text-white/60">Explainer clip · {m.turn.zone.name} · rendered with HyperFrames from the same registry values</div>
          <video src={clips[m.turn.zone.id]} controls autoPlay muted playsInline className="w-full mt-2" />
        </div>
      )}
      {showBuildup && <BuildupExplorer substrate={sub || "concrete"} buildup={m.turn?.zone?.buildup_mm || 200} onOpen={onOpen} />}
      {showInstall && <InstallCard code={codes[0]} onOpen={onOpen} prefer={/holz|timber/i.test(r.question) ? "timber" : /stahl|steel/i.test(r.question) ? "steel" : undefined} />}
      {hasViz && !showBuildup && !showInstall && (
        <div className="rounded-2xl overflow-hidden">
          <button onClick={() => setShowViz(!showViz)} className="text-xs text-white/60 hover:text-white mb-2">
            {showViz ? "▾ hide visual" : "▸ show visual"} · {r.viz.type.replace(/_/g, " ")}
          </button>
          {showViz && (
            <div className="bg-white/95 text-zinc-900 rounded-2xl p-3">
              <VizPanel viz={r.viz} data={r.viz_data} onOpen={onOpen} onPick={(s) => onAsk(`${r.question} ${s}`)} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function MemoryBadge({ mem }: { mem: any }) {
  const [done, setDone] = useState<string | null>(null);
  if (!mem) return null;
  const id = mem.id ?? mem.stored;
  const vote = async (verdict: string) => {
    await fetch(`/api/field/memory/${id}/feedback`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ verdict, by: userName() || "anonymous" }) });
    setDone(verdict);
  };
  const ago = mem.asked_at ? Math.max(1, Math.round((Date.now() / 1000 - mem.asked_at) / 60)) : null;
  return (
    <div className="mt-3 rounded-2xl bg-white/5 border border-white/10 px-3 py-2 text-xs">
      {mem.id ? (
        <div className="text-emerald-200">
          ⚡ From team memory: first asked by <b>{mem.asked_by}</b>
          {ago ? ` ${ago} min ago` : ""}, reused {mem.uses}×, similarity {mem.similarity}. No LLM call.
          <div className="text-white/50 mt-0.5">original question: "{mem.original_question}"</div>
          {mem.followups?.length > 0 && (
            <div className="mt-1.5 text-amber-100/90">
              Others then asked:
              {mem.followups.map((f: any, i: number) => (
                <div key={i} className="ml-2 text-white/70">
                  ↳ {f.question} <span className="text-white/45">— {f.answer?.slice(0, 140)}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="text-white/55">Saved to the team memory: the next person who asks this gets it instantly.</div>
      )}
      <div className="flex items-center gap-2 mt-2">
        {done ? (
          <span className="text-white/60">thanks: marked {done}</span>
        ) : (
          <>
            <span className="text-white/45">Was this clear?</span>
            <button onClick={() => vote("helpful")} className="px-2 py-0.5 rounded-full bg-white/10 hover:bg-white/20">👍 helpful</button>
            <button onClick={() => vote("unclear")} className="px-2 py-0.5 rounded-full bg-white/10 hover:bg-white/20">🤔 unclear</button>
            <button onClick={() => vote("wrong")} className="px-2 py-0.5 rounded-full bg-white/10 hover:bg-white/20">✗ wrong</button>
          </>
        )}
      </div>
    </div>
  );
}
