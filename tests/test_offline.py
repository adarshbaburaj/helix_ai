"""Offline mode: no remote LLM calls. Templates, registry lookups, the photo label check and the safety checks
still work; questions that need the model come back 'deferred, needs connection'."""
from __future__ import annotations

import json
import os
import subprocess
import sys

SCRIPT = r'''
import json, time
from helix_ai.engine import pipeline
from helix_ai.vision import perceive
out = {}
for key, q in (("matno", "Bitte die Materialnummer für die BS-6,1×300."),
               ("price", "Was kostet die BS-6,1×100 pro 100 Stück?"),
               ("false_premise", "Welche Materialnummer hat die BS-6,1×320?"),
               ("not_intended", "Qual è il valore di estrazione della BS-6,1 su calcestruzzo?"),
               ("install", "Welche Drehzahl empfiehlt SFS zum Setzen der BS-6,1 in Holz?"),
               ("open", "Was ist das isoweld Magnetset?")):
    t0 = time.perf_counter()
    r = pipeline.ask(q)
    out[key] = {"t": time.perf_counter() - t0, "answer": r["answer"], "outcome": r["outcome"], "verify": r["verify"],
                "llm_calls": len(r["trace"]["llm_calls"])}
pv = perceive.perceive(None, "", label_text="SFS BS-6,1×300 2158413")  # one digit misread
out["photo_misread"] = {"decision": pv["decision"], "cands": [c["number"] for m in pv["misread"] for c in m["candidates"]]}
pv = perceive.perceive(None, "", label_text="BS-6,1×300 2156413")
out["photo_exact"] = {"decision": pv["decision"], "exact": [e["item"] for e in pv["exact"]]}
print("JSON" + json.dumps(out, ensure_ascii=False))
'''


def test_offline_mode_paths():
    env = {**os.environ, "HELIX_OFFLINE": "1"}
    p = subprocess.run([sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, timeout=300)
    line = next((l for l in p.stdout.splitlines() if l.startswith("JSON")), None)
    assert line, p.stdout[-2000:] + p.stderr[-2000:]
    o = json.loads(line[4:])
    for k in ("matno", "price", "false_premise", "not_intended"):  # templates and safety refusals: unchanged offline
        assert o[k]["verify"]["template"] and o[k]["llm_calls"] == 0, k
    assert "2156413" in o["matno"]["answer"] and o["price"]["outcome"] == "no_answer"
    assert o["install"]["verify"]["fallback"] and "rpm" in o["install"]["answer"]  # registry facts verbatim
    assert o["open"]["verify"]["deferred"] and o["open"]["outcome"] == "no_answer"
    assert o["photo_misread"]["decision"] == "confirm" and "2156413" in o["photo_misread"]["cands"]
    assert o["photo_exact"]["decision"] == "exact" and o["photo_exact"]["exact"] == ["BS-6,1×300"]


def test_offline_toggle_api():
    from fastapi.testclient import TestClient

    from helix_ai import llm
    from helix_ai.api.main import app
    c = TestClient(app)
    try:
        assert c.post("/api/offline", json={"on": True}).json()["offline"] is True
        r = c.post("/api/ask", json={"question": "Bitte die Materialnummer für die BS-6,1×300.", "source": "test"}).json()
        assert r["verify"]["template"] and "2156413" in r["answer"]
        assert c.get("/api/health").json()["offline"] is True
    finally:
        c.post("/api/offline", json={"on": False})
    assert llm.OFFLINE is False
