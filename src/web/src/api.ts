export type Citation = {
  doc_id: string;
  doc_title: string;
  doc_type?: string;
  page: number | null;
  section?: string | null;
  citation: string;
  quote?: string | null;
};

export type Viz = { type: string; [k: string]: unknown };

export type AskResult = {
  question: string;
  lang: string;
  outcome: "answer" | "no_answer" | "clarify" | "error";
  answer: string;
  text: string;
  voice: string;
  citations: Citation[];
  confidence: "high" | "medium" | "low";
  confidence_label: string;
  follow_up_question: string | null;
  claims: { text: string; evidence_id: string; quote: string }[];
  viz: Viz;
  viz_data: any;
  route: { intent: string; rule: string; missing: string[]; entities: any; model: string };
  verify: {
    ok: boolean;
    violations: string[];
    claims_dropped: number;
    repairs: number;
    fallback: boolean;
    template?: boolean;
    deferred?: boolean;
    chain?: { model: string; endpoint: string; ok?: boolean; error?: string }[];
  };
  timings: Record<string, number>;
  trace: {
    route?: string;
    rule?: string;
    facts: { id: string; kind: string; text: string; doc_id?: string; page?: number }[];
    evidence: { id: string; citation: string; score: number; doc_id: string; page: number }[];
    model?: string;
    llm_calls: { model: string; latency_s: number; cached: boolean; repair?: boolean }[];
    llm_error?: string;
  };
  perception?: any;
  image_url?: string;
  voice_url?: string;
};

export async function ask(question: string, lang?: string): Promise<AskResult> {
  const r = await fetch("/api/ask", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ question, lang: lang || null, source: "dashboard" }),
  });
  if (!r.ok) throw new Error(`ask failed: ${r.status}`);
  return r.json();
}

export async function askMultimodal(fd: FormData): Promise<AskResult> {
  const r = await fetch("/api/ask_multimodal", { method: "POST", body: fd });
  if (!r.ok) throw new Error(`ask_multimodal failed: ${r.status} ${await r.text()}`);
  return r.json();
}

export async function getJSON<T = any>(url: string): Promise<T> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

export const pageUrl = (doc_id: string, page: number, quote?: string | null) =>
  `/api/page/${encodeURIComponent(doc_id)}/${page}.png${quote ? `?q=${encodeURIComponent(quote)}` : ""}`;

export const SUBSTRATE_LABEL: Record<string, string> = {
  steel: "Steel",
  timber: "Timber",
  concrete: "Concrete",
  aerated_concrete: "Aerated concrete",
  critical: "Critical",
  any: "All",
};

export async function setOffline(on: boolean): Promise<{ offline: boolean; gateway_down: boolean }> {
  const r = await fetch("/api/offline", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ on }) });
  return r.json();
}
