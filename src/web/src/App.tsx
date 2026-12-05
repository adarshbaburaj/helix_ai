import { useEffect, useRef, useState } from "react";
import { ask, askMultimodal, AskResult, getJSON, setOffline } from "./api";
import SourceViewer, { SourceRef } from "./components/SourceViewer";
import VizPanel from "./components/Viz";
import { AnswerCard, Auditor, Copilot, EvalTab, EvidenceRecord, Session, Trace } from "./components/Panels";
import FieldCopilot from "./components/Field";
import ChatHome from "./components/ChatHome";
import { TopBar } from "./components/Shell";
import LiveView from "./components/LiveView";

const TABS = ["Chat", "Ask", "Field copilot", "Selection copilot", "Knowledge auditor", "Evaluation", "Glasses session", "Live view"] as const;
type Tab = (typeof TABS)[number];

const EXAMPLES = [
  "Welche Drehzahl und welches Gerät empfiehlt SFS zum Setzen der BS-6,1 in Holz?",
  "Bitte die Materialnummer für die BS-6,1×320.",
  "Quelle est la valeur d'arrachement d'une membrane PVC de 2,0 mm avec isoweld ?",
  "Welche TIA und Tüllenlänge brauche ich für 250 mm Aufbau auf Beton?",
  "What is the difference between isofast, isotak and isoweld?",
  "Passt die Tülle auf unsere Schraube?",
];

export default function App() {
  const HASH: Record<string, Tab> = { "#field": "Field copilot", "#ask": "Ask", "#evaluation": "Evaluation", "#auditor": "Knowledge auditor", "#glasses": "Glasses session", "#live": "Live view" };
  const [tab, setTabRaw] = useState<Tab>(() => HASH[location.hash] ?? "Chat");
  const setTab = (t: Tab) => {
    setTabRaw(t);
    const h = Object.keys(HASH).find((k) => HASH[k] === t);
    history.replaceState(null, "", h ?? location.pathname + location.search);
  };
  const [q, setQ] = useState("");
  const [lang, setLang] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [res, setRes] = useState<AskResult | null>(null);
  const [refs, setRefs] = useState<SourceRef[]>([]);
  const [active, setActive] = useState(0);
  const [live, setLive] = useState(false);
  const [offline, setOff] = useState(false);
  useEffect(() => {
    getJSON("/api/offline").then((d) => setOff(!!d.offline)).catch(() => {});
  }, []);
  const [feed, setFeed] = useState<{ ts: number; source: string; result: AskResult }[]>([]);
  const [rec, setRec] = useState<MediaRecorder | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const show = (r: AskResult) => {
    setRes(r);
    const rs = r.citations.filter((c) => c.page).map((c) => ({ doc_id: c.doc_id, page: c.page as number, quote: c.quote, label: c.citation }));
    setRefs(rs);
    setActive(0);
  };

  const run = async (question: string) => {
    if (!question.trim()) return;
    setQ(question);
    setBusy(true);
    setErr(null);
    setTab("Ask");
    try {
      show(await ask(question, lang || undefined));
    } catch (e: any) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };

  const runMultimodal = async (fd: FormData) => {
    setBusy(true);
    setErr(null);
    try {
      if (q) fd.append("text", q);
      if (lang) fd.append("lang", lang);
      fd.append("source", "dashboard");
      const r = await askMultimodal(fd);
      setQ(r.question);
      show(r);
    } catch (e: any) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };

  const openSource = (s: SourceRef) => {
    const i = refs.findIndex((r) => r.doc_id === s.doc_id && r.page === s.page && r.quote === s.quote);
    if (i >= 0) return setActive(i);
    setRefs([...refs, s]);
    setActive(refs.length);
  };

  const toggleMic = async () => {
    if (rec) {
      rec.stop();
      setRec(null);
      return;
    }
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const mr = new MediaRecorder(stream);
    const chunks: Blob[] = [];
    mr.ondataavailable = (e) => chunks.push(e.data);
    mr.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      const fd = new FormData();
      fd.append("audio", new Blob(chunks, { type: mr.mimeType }), "question.webm");
      runMultimodal(fd);
    };
    mr.start();
    setRec(mr);
  };

  useEffect(() => {
    let ws: WebSocket | null = null;
    let stop = false;
    const connect = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/session`);
      ws.onopen = () => setLive(true);
      ws.onclose = () => {
        setLive(false);
        if (!stop) setTimeout(connect, 2000);
      };
      ws.onmessage = (m) => {
        const msg = JSON.parse(m.data);
        window.dispatchEvent(new CustomEvent("helix-ws", { detail: msg }));
        if (msg.type === "answer" && msg.source !== "dashboard") {
          setFeed((f) => [{ ts: msg.ts, source: msg.source, result: msg.result }, ...f].slice(0, 50));
          show(msg.result);
        }
      };
    };
    connect();
    return () => {
      stop = true;
      ws?.close();
    };
  }, []);

  // Chat (default): full-screen glass view; the classic tabs stay one click away in its top pill
  const NAV: Record<string, Tab> = { Chat: "Chat", Field: "Field copilot", Ask: "Ask", Evaluation: "Evaluation", Auditor: "Knowledge auditor", Glasses: "Glasses session", Live: "Live view" };
  // the chat stays mounted (hidden on other tabs) so its conversation survives switching tabs
  const chat = (
    <div style={{ display: tab === "Chat" ? "block" : "none" }}>
      <ChatHome nav={Object.keys(NAV)} onNav={(t) => setTab(NAV[t])} live={live} active={tab === "Chat"} />
    </div>
  );
  if (tab === "Chat") return chat;

  const current = Object.keys(NAV).find((k) => NAV[k] === tab) ?? "Ask";
  return (
    <>
    {chat}
    <div className="chat-bg min-h-screen flex flex-col">
      <TopBar nav={Object.keys(NAV)} current={current} onNav={(t) => setTab(NAV[t])} live={live} />
      <div className="mx-6 mb-6 rounded-[28px] bg-white/92 backdrop-blur-xl shadow-2xl overflow-hidden flex-1 flex flex-col" style={{ background: "rgba(250,250,250,.94)" }}>
      {tab === "Ask" && (
      <header className="px-5 py-3 flex flex-wrap items-center gap-3 border-b border-zinc-200">
        <form
          className="flex-1 flex gap-2 min-w-[320px]"
          onSubmit={(e) => {
            e.preventDefault();
            run(q);
          }}
        >
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Ask in DE / EN / FR / IT, e.g. Welche Drehzahl für BS-6,1 in Holz?"
            className="flex-1 rounded px-3 py-2 text-zinc-900 bg-white border border-zinc-300"
          />
          <button disabled={busy} className="px-4 rounded bg-amber-500 text-zinc-900 font-semibold disabled:opacity-50">
            {busy ? "…" : "Ask"}
          </button>
        </form>
        <input
          ref={fileRef}
          type="file"
          accept="image/*"
          capture="environment"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (!f) return;
            const fd = new FormData();
            fd.append("image", f);
            runMultimodal(fd);
            e.target.value = "";
          }}
        />
        <button onClick={() => fileRef.current?.click()} className="px-3 py-2 rounded bg-zinc-800 hover:bg-zinc-700 text-white text-sm" title="photo of a label or part">
          📷 Photo
        </button>
        <button onClick={toggleMic} className={`px-3 py-2 rounded text-sm text-white ${rec ? "bg-red-600" : "bg-zinc-800 hover:bg-zinc-700"}`}>
          🎙 {rec ? "Stop" : "Mic"}
        </button>
        <select value={lang} onChange={(e) => setLang(e.target.value)} className="rounded px-2 py-2 text-zinc-900 text-sm bg-white">
          <option value="">lang: auto</option>
          <option value="de">DE</option>
          <option value="en">EN</option>
          <option value="fr">FR</option>
          <option value="it">IT</option>
        </select>
        <button
          onClick={async () => setOff((await setOffline(!offline)).offline)}
          title="Offline: no LLM calls. Templates, registry lookups, photo label check and safety checks keep working; other questions are deferred."
          className={`px-3 py-2 rounded text-sm text-white ${offline ? "bg-red-700" : "bg-zinc-800 hover:bg-zinc-700"}`}
        >
          {offline ? "○ offline" : "● LLM online"}
        </button>
      </header>
      )}

      <main className="flex-1 p-5">
        {err && <div className="mb-3 p-3 rounded bg-red-50 border border-red-200 text-sm text-red-800">{err}</div>}
        {tab === "Ask" && (
          <div className="flex flex-col gap-4">
            {!res && (
              <div className="bg-white rounded-lg border border-zinc-200 p-4">
                <div className="text-sm text-zinc-600 mb-2">Try:</div>
                <div className="flex flex-wrap gap-2">
                  {EXAMPLES.map((e) => (
                    <button key={e} onClick={() => run(e)} className="text-sm text-left px-3 py-1.5 rounded border border-zinc-300 hover:bg-amber-50">
                      {e}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {res && (
              <>
                <div className="grid lg:grid-cols-2 gap-4 items-stretch">
                  <div className="flex flex-col gap-4">
                    {res.image_url && <img src={res.image_url} className="max-h-48 self-start rounded border" alt="captured" />}
                    <AnswerCard r={res} onOpen={openSource} onAsk={run} />
                    <VizPanel
                      viz={res.viz}
                      data={res.viz_data}
                      onOpen={openSource}
                      onPick={(s) => run(`${res.question} ${s}`)}
                      onLabel={(t) => {
                        const fd = new FormData();
                        fd.append("label_text", t);
                        runMultimodal(fd);
                      }}
                    />
                  </div>
                  <div className="bg-white rounded-lg border border-zinc-200 shadow-sm h-[78vh] sticky top-4 overflow-hidden">
                    <SourceViewer refs={refs} active={active} setActive={setActive} />
                  </div>
                </div>
                <EvidenceRecord r={res} />
                <Trace r={res} />
              </>
            )}
          </div>
        )}
        {tab === "Field copilot" && <FieldCopilot onOpen={(s) => (openSource(s), setTab("Ask"))} />}
        {tab === "Selection copilot" && <Copilot onOpen={(s) => (openSource(s), setTab("Ask"))} />}
        {tab === "Knowledge auditor" && <Auditor />}
        {tab === "Evaluation" && <EvalTab />}
        {tab === "Live view" && <LiveView />}
        {tab === "Glasses session" && <Session feed={feed} onSelect={(r) => (show(r), setTab("Ask"))} />}
      </main>
      <footer className="px-5 py-2 text-[11px] text-zinc-500">
        Answers are generated by Apertus from SFS documents and checked by code. Not a basis for engineering decisions: verify with SFS technical support.
      </footer>
      </div>
    </div>
    </>
  );
}
