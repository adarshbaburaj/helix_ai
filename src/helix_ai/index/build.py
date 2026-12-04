"""Build the retrieval index (SPEC §6.4, P5).

uv run python -m helix_ai.index.build [--no-dense]

- data/index/pages.sqlite : page metadata + FTS5 (BM25) over title, normalised text and product-code keys
- data/index/dense.npy     : BGE-M3 embeddings (float16, L2-normalised) aligned with dense_rids.json
All of data/ is gitignored: no SFS text or embeddings leave this machine.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time

import numpy as np

from ..config import settings
from ..normalize import code_key, norm_text

DENSE_MODEL = "BAAI/bge-m3"


def alnum_key(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", code_key(code).replace("×", "x"))


def page_codes_text(rec: dict) -> str:
    keys = set()
    for c in rec.get("product_codes") or []:
        keys.add(alnum_key(c))
    for m in re.finditer(r"([A-Z][A-Za-z0-9\-,]+)×(\d+)", rec["text"]):
        keys.add(alnum_key(f"{m.group(1)}×{m.group(2)}"))
    return " ".join(sorted(keys))


def device() -> str:
    import torch
    return "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")


def embed_texts(texts: list[str], batch: int = 16) -> np.ndarray:
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(DENSE_MODEL, device=device())
    model.max_seq_length = 512
    return model.encode(texts, batch_size=batch, normalize_embeddings=True, show_progress_bar=True,
                        convert_to_numpy=True).astype(np.float16)


def dense_text(r: dict) -> str:
    head = f"{r['doc_title']} | {r.get('section') or ''} | p.{r['page']}"
    return head + "\n" + re.sub(r"\s+", " ", r["text"])[:2000]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-dense", action="store_true")
    a = ap.parse_args()
    recs = [json.loads(l) for l in (settings.parsed_dir / "pages.jsonl").open()]
    recs = [r for r in recs if not r.get("skip") and r.get("text", "").strip()]
    settings.index_dir.mkdir(parents=True, exist_ok=True)
    db_path = settings.index_dir / "pages.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    con.executescript("""
    CREATE TABLE pages (rid TEXT PRIMARY KEY, doc_id TEXT, doc_title TEXT, doc_type TEXT, lang TEXT, version TEXT,
      date TEXT, page INT, n_pages INT, section TEXT, sections TEXT, rel_path TEXT, locator TEXT, prior REAL, year INT,
      fr_info_no TEXT, product_codes TEXT, near_dup_cluster INT, superseded INT, text TEXT, layout TEXT);
    CREATE VIRTUAL TABLE pages_fts USING fts5(rid UNINDEXED, title, body, codes, tokenize='unicode61 remove_diacritics 2');
    """)
    for r in recs:
        con.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            r["rid"], r["doc_id"], r["doc_title"], r["doc_type"], r["lang"], r.get("version"), r.get("date"),
            r["page"], r["n_pages"], r.get("section"), json.dumps(r.get("sections") or []), r["rel_path"],
            r.get("locator"), r.get("prior", 0.5), r.get("year"), r.get("fr_info_no"),
            json.dumps(r.get("product_codes") or []), r.get("near_dup_cluster"), int(bool(r.get("superseded"))),
            r["text"], r.get("layout") or r["text"]))
        con.execute("INSERT INTO pages_fts VALUES (?,?,?,?)",
                    (r["rid"], norm_text(r["doc_title"]), norm_text(r["text"]), page_codes_text(r)))
    con.commit()
    con.close()
    print(f"FTS5: {len(recs)} pages → {db_path}")
    if a.no_dense:
        return
    t0 = time.time()
    emb = embed_texts([dense_text(r) for r in recs])
    np.save(settings.index_dir / "dense.npy", emb)
    (settings.index_dir / "dense_rids.json").write_text(json.dumps([r["rid"] for r in recs]))
    print(f"dense: {emb.shape} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
