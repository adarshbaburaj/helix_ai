"""Phase 0 dataset report (SPEC §4, P1).

uv run python -m helix_ai.ingest.inventory data/raw

Writes data/inventory.parquet (gitignored) and outputs/inventory.md (metadata only, no document text).
"""
from __future__ import annotations

import hashlib
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd
from datasketch import MinHash, MinHashLSH

from ..config import settings
from ..normalize import detect_lang
from .doctype import classify


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _probe(args: tuple[str, str]) -> dict:
    path, root = Path(args[0]), Path(args[1])
    meta = classify(path, root).as_dict()
    ext = path.suffix.lower().lstrip(".")
    rec = {**meta, "path": str(path), "ext": ext, "size": path.stat().st_size,
           "folder": meta["rel_path"].split("/")[0], "sha256": _sha256(path),
           "pages": None, "text_layer": None, "first_text": "", "error": None}
    try:
        if ext == "pdf":
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(str(path))
            rec["pages"] = len(pdf)
            txt = []
            for i in range(min(2, len(pdf))):
                tp = pdf[i].get_textpage()
                txt.append(tp.get_text_range())
                tp.close()
            pdf.close()
            rec["first_text"] = "\n".join(txt)
            rec["text_layer"] = len(rec["first_text"].strip()) > 50
        elif ext in ("txt", "srt"):
            rec["first_text"] = path.read_text(errors="ignore")[:6000]
            rec["text_layer"] = True
        elif ext == "docx":
            import docx
            d = docx.Document(str(path))
            rec["first_text"] = "\n".join(p.text for p in d.paragraphs)[:6000]
            rec["text_layer"] = True
        elif ext == "pptx":
            from pptx import Presentation
            pr = Presentation(str(path))
            rec["pages"] = len(pr.slides)
            rec["first_text"] = "\n".join(sh.text_frame.text for s in list(pr.slides)[:3] for sh in s.shapes
                                          if sh.has_text_frame)[:6000]
            rec["text_layer"] = True
        elif ext == "xlsx":
            import openpyxl
            wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
            rec["pages"] = len(wb.sheetnames)
            rec["sheets"] = "|".join(wb.sheetnames)
            wb.close()
            rec["text_layer"] = True
    except Exception as e:  # noqa: BLE001
        rec["error"] = repr(e)[:300]
    if rec["first_text"]:
        rec["lang_guess"] = detect_lang(rec["first_text"][:4000])
    else:
        rec["lang_guess"] = None
    return rec


def _minhash(text: str) -> MinHash:
    words = re.findall(r"\w+", text.lower())
    m = MinHash(num_perm=128)
    for i in range(max(1, len(words) - 4)):
        m.update(" ".join(words[i:i + 5]).encode())
    return m


def main(root: Path) -> None:
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith("."))
    with ProcessPoolExecutor() as ex:
        recs = list(ex.map(_probe, [(str(p), str(root)) for p in files], chunksize=8))
    df = pd.DataFrame(recs)

    # exact duplicates
    dup_groups = df.groupby("sha256")["rel_path"].apply(list)
    dup_groups = dup_groups[dup_groups.apply(len) > 1]
    df["exact_dup_group"] = df["sha256"].map({h: i for i, h in enumerate(dup_groups.index)})

    # near-duplicates on first 2 pages (text-bearing files only)
    lsh = MinHashLSH(threshold=0.9, num_perm=128)
    mh = {}
    for i, t in df["first_text"].items():
        if isinstance(t, str) and len(t) > 200:
            mh[i] = _minhash(t)
            lsh.insert(str(i), mh[i])
    parent = {i: i for i in mh}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, m in mh.items():
        for j in lsh.query(m):
            a, b = find(i), find(int(j))
            if a != b:
                parent[b] = a
    clusters = defaultdict(list)
    for i in mh:
        clusters[find(i)].append(i)
    cid = {}
    for k, (root_i, members) in enumerate(sorted(clusters.items(), key=lambda kv: -len(kv[1]))):
        for m_ in members:
            cid[m_] = k if len(members) > 1 else None
    df["near_dup_cluster"] = df.index.map(lambda i: cid.get(i))
    df["first_text_chars"] = df["first_text"].fillna("").str.len()
    out_df = df.drop(columns=["first_text"])

    settings.data_dir.mkdir(exist_ok=True)
    out_df.to_parquet(settings.data_dir / "inventory.parquet", index=False)

    # ------------------------------------------------ markdown report (metadata only)
    L = ["# Dataset inventory", "", f"Files: **{len(df)}**, total size **{df['size'].sum()/1e6:.0f} MB**", ""]
    L += ["## Per doc_type", "", "| doc_type | files | pages | MB | no text layer | near-dup clusters | errors |", "|---|---|---|---|---|---|---|"]
    for dt, g in df.groupby("doc_type"):
        ncl = g["near_dup_cluster"].dropna().nunique()
        L.append(f"| {dt} | {len(g)} | {int(g['pages'].fillna(0).sum())} | {g['size'].sum()/1e6:.1f} | "
                 f"{int((g['text_layer'] == False).sum())} | {ncl} | {int(g['error'].notna().sum())} |")  # noqa: E712
    L += ["", "## Language guess per doc_type (from first pages)", "", "| doc_type | languages |", "|---|---|"]
    for dt, g in df.groupby("doc_type"):
        L.append(f"| {dt} | {dict(Counter(g['lang_guess'].dropna()))} |")
    L += ["", f"## Exact duplicate groups: {len(dup_groups)}", ""]
    for paths in list(dup_groups)[:20]:
        L.append("- " + " = ".join(f"`{p}`" for p in paths))
    big = sorted(((k, v) for k, v in clusters.items() if len(v) > 1), key=lambda kv: -len(kv[1]))
    L += ["", f"## Near-duplicate clusters (MinHash ≥ 0.9 on first 2 pages): {len(big)}", ""]
    for _, members in big[:15]:
        ex_ = df.loc[members[0], "rel_path"]
        L.append(f"- {len(members)} files, e.g. `{ex_}` (types: {dict(Counter(df.loc[members, 'doc_type']))})")
    L += ["", "## 30 largest files", "", "| MB | pages | doc_type | path |", "|---|---|---|---|"]
    for _, r in df.sort_values("size", ascending=False).head(30).iterrows():
        L.append(f"| {r['size']/1e6:.1f} | {'' if pd.isna(r['pages']) else int(r['pages'])} | {r['doc_type']} | `{r['rel_path']}` |")
    errs = df[df["error"].notna()]
    if len(errs):
        L += ["", "## Errors", ""] + [f"- `{r['rel_path']}`: {r['error']}" for _, r in errs.iterrows()]
    no_text = df[(df["ext"] == "pdf") & (df["text_layer"] == False)]  # noqa: E712
    if len(no_text):
        L += ["", f"## PDFs without a text layer ({len(no_text)}) — need OCR", ""] + [f"- `{p}`" for p in no_text["rel_path"]]
    settings.outputs_dir.mkdir(exist_ok=True)
    (settings.outputs_dir / "inventory.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:40]))
    print(f"\n… full report: outputs/inventory.md ; table: data/inventory.parquet")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else settings.raw_dir).resolve())
