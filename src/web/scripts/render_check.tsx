import { renderToStaticMarkup } from "react-dom/server";
import VizPanel from "../src/components/Viz";
import { readFileSync } from "node:fs";
const payloads = JSON.parse(readFileSync(process.argv[2], "utf8"));

let bad = 0;
for (const [qid, p] of Object.entries(payloads as Record<string, any>)) {
  let html = "";
  try {
    html = renderToStaticMarkup(<VizPanel viz={p.viz} data={p.data} onOpen={() => {}} onPick={() => {}} />);
  } catch (e) {
    bad++;
    console.log(qid, "CRASH", String(e));
    continue;
  }
  const t = p.viz?.type ?? "none";
  const want = t === "none" ? html === "" : html.length > 200;
  if (!want) bad++;
  const text = html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  console.log(`${qid.padEnd(7)} ${t.padEnd(15)} ${String(html.length).padStart(6)}  ${want ? "ok " : "BAD"} ${text.slice(0, 110)}`);
}
console.log(bad ? `${bad} problems` : "all panels rendered");
process.exit(bad ? 1 : 0);
