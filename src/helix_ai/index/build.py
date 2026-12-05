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
    ap.add_argument("--sections-only", action="store_true", help="rebuild only the catalogue section records")
    a = ap.parse_args()
    if a.sections_only:
        build_sections(dense=not a.no_dense)
        return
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
    if not a.no_dense:
        t0 = time.time()
        emb = embed_texts([dense_text(r) for r in recs])
        np.save(settings.index_dir / "dense.npy", emb)
        (settings.index_dir / "dense_rids.json").write_text(json.dumps([r["rid"] for r in recs]))
        print(f"dense: {emb.shape} in {time.time() - t0:.0f}s")
    build_sections(dense=not a.no_dense)


SEC = "#s"  # section record id: <page rid>#s<n>


def build_sections(dense: bool = True) -> None:
    """Catalogue section records (index/sections.py): rows in `sections`, in pages_fts and appended to dense.npy.
    Idempotent: old section rows / vectors are replaced."""
    from .sections import catalogue_sections
    con = sqlite3.connect(settings.index_dir / "pages.sqlite")
    con.row_factory = sqlite3.Row
    con.executescript("""CREATE TABLE IF NOT EXISTS sections (rid TEXT PRIMARY KEY, page_rid TEXT, doc_id TEXT, page INT,
                         title TEXT, text TEXT); DELETE FROM sections;""")
    con.execute("DELETE FROM pages_fts WHERE rid LIKE ?", (f"%{SEC}%",))
    rows = []
    for r in con.execute("SELECT * FROM pages WHERE doc_type = 'catalogue'").fetchall():
        rec = dict(r)
        rec["product_codes"] = json.loads(rec["product_codes"] or "[]")
        for n, s in enumerate(catalogue_sections(rec), start=1):
            rows.append((f"{rec['rid']}{SEC}{n}", rec["rid"], rec["doc_id"], rec["page"], s["title"], s["text"],
                         rec["doc_title"], page_codes_text({**rec, "text": s["text"]})))
    for rid, prid, did, pg, title, text, dt, codes in rows:
        con.execute("INSERT INTO sections VALUES (?,?,?,?,?,?)", (rid, prid, did, pg, title, text))
        con.execute("INSERT INTO pages_fts VALUES (?,?,?,?)", (rid, norm_text(dt + " " + title), norm_text(text), codes))
    con.commit()
    con.close()
    print(f"sections: {len(rows)} catalogue section records")
    if not dense:
        return
    ip = settings.index_dir
    emb = np.load(ip / "dense.npy")
    rids = json.loads((ip / "dense_rids.json").read_text())
    keep = [i for i, r in enumerate(rids) if SEC not in r]
    t0 = time.time()
    sec = embed_texts([f"{dt} | {title} | p.{pg}\n" + re.sub(r"\s+", " ", text)[:2000]
                       for _, _, _, pg, title, text, dt, _ in rows])
    np.save(ip / "dense.npy", np.concatenate([emb[keep], sec.astype(emb.dtype)]))
    (ip / "dense_rids.json").write_text(json.dumps([rids[i] for i in keep] + [r[0] for r in rows]))
    print(f"dense sections: {sec.shape} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
