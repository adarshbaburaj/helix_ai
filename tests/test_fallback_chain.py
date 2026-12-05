"""Fallback chain templates → 70B → 8B → LLM_FALLBACK → evidence-only, exercised against fake (unresolvable) endpoints.
Runs in a subprocess because settings are read from the environment at import time. No network is needed:
*.invalid never resolves, so every link fails at connect time."""
from __future__ import annotations

import json
import os
import subprocess
import sys

SCRIPT = r'''
import json, time
from helix_ai.engine import pipeline
out = {}
for key, q in (("template", "Bitte die Materialnummer für die BS-6,1×300."),
               ("open", "Was ist das isoweld Magnetset?"),
               ("registry", "Welche Drehzahl empfiehlt SFS zum Setzen der BS-6,1 in Holz?")):
    t0 = time.perf_counter()
    r = pipeline.ask(q)
    out[key] = {"t": time.perf_counter() - t0, "answer": r["answer"], "verify": r["verify"], "model": r["route"]["model"]}
print("JSON" + json.dumps(out, ensure_ascii=False))
'''


def run(env_extra: dict) -> dict:
    env = {**os.environ, "LLM_BASE_URL": "https://api.keera-fake.invalid/v1", "LLM_CACHE_READ": "0", **env_extra}
    p = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, timeout=300)
    line = next((l for l in p.stdout.splitlines() if l.startswith("JSON")), None)
    assert line, p.stdout[-2000:] + p.stderr[-2000:]
    return json.loads(line[4:])


def test_chain_with_fake_gateway_and_fake_fallback():
    out = run({"LLM_FALLBACK_BASE_URL": "https://fallback.apertus-fake.invalid/v1", "LLM_FALLBACK_NAME": "swiss-ai/Apertus-v1.5-70B"})
    assert out["template"]["verify"]["template"] and "2156413" in out["template"]["answer"]
    o = out["open"]
    chain = o["verify"]["chain"]
    assert [c["endpoint"] for c in chain] == ["main", "main", "fallback"] and all(c.get("error") for c in chain)
    assert o["verify"]["deferred"] and o["answer"].startswith("Zurückgestellt")
    r = out["registry"]  # verified registry facts survive an outage, verbatim
    assert r["verify"]["fallback"] and not r["verify"]["deferred"] and "rpm" in r["answer"]


def test_non_apertus_fallback_is_refused():
    out = run({"LLM_FALLBACK_BASE_URL": "https://other.fake.invalid/v1", "LLM_FALLBACK_NAME": "gpt-4o"})
    chain = out["open"]["verify"]["chain"]
    assert chain[-1]["endpoint"] == "fallback" and "not an Apertus model" in chain[-1]["error"]
