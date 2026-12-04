"""Preflight: check everything the demo and the batch run need, before the jury sees it.

uv run python -m helix_ai.preflight            # full check, real LLM calls (a few tokens each)
uv run python -m helix_ai.preflight --no-llm   # local checks only

Exit code 1 if anything is FAIL. Keys are never printed.
Chain checked: templates → 70B → 8B → LLM_FALLBACK endpoint (if configured) → evidence-only.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time

from . import llm
from .config import REPO_ROOT, settings

ROWS: list[tuple[str, str, str]] = []


def rec(status: str, what: str, detail: str = "") -> None:
    ROWS.append((status, what, detail))
    print(f"{status:5} {what:42} {detail}", flush=True)


def check_local() -> None:
    rec("OK" if (REPO_ROOT / ".env").exists() else "WARN", ".env present", "(values come from the environment otherwise)")
    for name, val in (("LLM_BASE_URL", settings.llm_base_url), ("LLM_API_KEY", settings.llm_api_key)):
        rec("OK" if val else "FAIL", f"{name} set", "set" if val else "missing")
    rec("OK", "models", f"main {settings.llm_name} · fast {settings.llm_fast_name} · 70B cap {settings.llm_main_timeout_s:.0f}s")
    if settings.llm_fallback_base_url:
        ok = "apertus" in settings.llm_fallback_name.lower()
        rec("OK" if ok else "FAIL", "LLM_FALLBACK endpoint", f"{settings.llm_fallback_name}" + ("" if ok else " is not Apertus: refused"))
    else:
        rec("INFO", "LLM_FALLBACK endpoint", "not configured (chain: 70B → 8B → evidence-only)")
    rec("WARN" if settings.offline else "OK", "offline mode", "ON: no LLM calls" if settings.offline else "off")
    if settings.registry_path.exists():
        con = sqlite3.connect(settings.registry_path)
        n = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("product", "variant", "matno", "combo")}
        rec("OK" if n["variant"] else "FAIL", "registry", ", ".join(f"{k} {v}" for k, v in n.items()))
    else:
        rec("FAIL", "registry", f"{settings.registry_path} missing: run helix_ai.registry.extract")
    idx = list(settings.index_dir.glob("*")) if settings.index_dir.exists() else []
    rec("OK" if idx else "FAIL", "retrieval index", f"{len(idx)} files in {settings.index_dir.name}/")
    from .engine import fr_images
    rec("OK" if fr_images.index() else "WARN", "FR system renders", f"{len(fr_images.index())} images")
    dist = REPO_ROOT / "src" / "web" / "dist" / "index.html"
    rec("OK" if dist.exists() else "WARN", "dashboard build", "src/web/dist" if dist.exists() else "run: cd src/web && npm run build")
    t0 = time.perf_counter()
    from .engine import pipeline
    r = pipeline.ask("Bitte die Materialnummer für die BS-6,1×300.")
    ok = "2156413" in r["answer"]
    rec("OK" if r["verify"].get("template") else "FAIL", "template path (no LLM)",
        f"{time.perf_counter() - t0:.2f}s · {r['answer'][:60]!r}" + ("" if ok else " (unexpected text)"))


def _probe(label: str, model: str, base_url: str | None = None, api_key: str | None = None) -> None:
    t0 = time.perf_counter()
    try:
        out, res = llm.chat_json([{"role": "user", "content": "Reply with JSON {\"ok\": true}."}],
                                 {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                                  "additionalProperties": False},
                                 name="probe", model=model, max_tokens=20, use_cache=False, retries=1,
                                 deadline=time.monotonic() + 30, base_url=base_url, api_key=api_key)
        rec("OK" if isinstance(out, dict) and out.get("ok") is True else "WARN", label,
            f"{time.perf_counter() - t0:.1f}s · json mode {llm.get_json_mode()}")
    except llm.LLMError as e:
        rec("FAIL", label, f"{type(e).__name__}: {str(e)[:120]}")


def check_llm() -> None:
    try:
        models = llm.list_models()
        miss = [m for m in (settings.llm_name, settings.llm_fast_name) if m not in models]
        rec("WARN" if miss else "OK", "gateway /models", f"{len(models)} models" + (f"; missing {miss}" if miss else ""))
    except Exception as e:  # noqa: BLE001
        rec("FAIL", "gateway /models", f"{type(e).__name__}: {str(e)[:120]}")
        llm.mark_down(settings.llm_base_url)
    if llm.endpoint_down(settings.llm_base_url):
        rec("FAIL", "70B probe", "skipped: gateway unreachable")
        rec("FAIL", "8B probe", "skipped: gateway unreachable")
    else:
        _probe("70B probe", settings.llm_name)
        _probe("8B probe", settings.llm_fast_name)
    if settings.llm_fallback_base_url and "apertus" in settings.llm_fallback_name.lower():
        _probe("fallback endpoint probe", settings.llm_fallback_name, settings.llm_fallback_base_url, settings.llm_fallback_api_key)
    # end-to-end: an open question must come back answered, deferred or evidence-only within the cap, never crash
    from .engine import pipeline
    t0 = time.perf_counter()
    prev = llm.READ_CACHE
    llm.READ_CACHE = False
    try:
        r = pipeline.ask("Was ist das isoweld Magnetset?")
    finally:
        llm.READ_CACHE = prev
    path = "deferred" if r["verify"].get("deferred") else (r["route"]["model"] or "?")
    status = "OK" if not r["verify"].get("deferred") and not r["verify"].get("fallback") else "WARN"
    rec(status, "end-to-end LLM question", f"{time.perf_counter() - t0:.1f}s · path {path} · chain "
        + " → ".join(f"{c['model'].split('/')[-1]}@{c['endpoint']}:{'ok' if c.get('ok') else 'fail'}" for c in r["verify"].get("chain", [])))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args()
    check_local()
    if not a.no_llm and not settings.offline:
        check_llm()
    fails = [r for r in ROWS if r[0] == "FAIL"]
    print(f"\n{len(ROWS)} checks: {len(fails)} FAIL, {sum(r[0] == 'WARN' for r in ROWS)} WARN")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
