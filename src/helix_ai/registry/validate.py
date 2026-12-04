"""Every registry value must appear in its source page text after normalisation (SPEC §5.2).
Failures are dropped and logged to outputs/registry_rejects.tsv (gitignored)."""
from __future__ import annotations

from ..config import settings
from ..normalize import norm_text, numbers_in

CHECK_FIELDS = {
    "variant": ["mat_no", "length_mm", "packing_unit", "tl_mm", "cl_min_mm", "cl_max_mm"],
    "install_param": ["value"],
    "combo": ["sleeve_length_mm", "clamp_min_mm", "clamp_max_mm"],
}


def _num_str(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def validate(kind: str, rows: list[dict], page_text: dict) -> tuple[list[dict], list[dict]]:
    ok, rej = [], []
    cache: dict = {}
    for r in rows:
        key = (r["src_doc"], r["src_page"])
        if key not in cache:
            t = page_text.get(key, "")
            cache[key] = (norm_text(t), numbers_in(t))
        txt, nums = cache[key]
        bad = []
        for f in CHECK_FIELDS.get(kind, []):
            v = r.get(f)
            if v is None or v == "" or v == "true":
                continue
            if f == "value" and r.get("param") in ("predrill_tool",):
                if norm_text(str(v)) not in txt:
                    bad.append(f)
                continue
            parts = [p for p in str(v).replace("–", " ").split() if any(ch.isdigit() for ch in p)]
            for p in parts or [_num_str(v)]:
                p = _num_str(float(p.replace(",", "."))) if p.replace(",", "").replace(".", "").isdigit() else p
                if p not in nums and norm_text(p) not in txt:
                    bad.append(f"{f}={v}")
        if "item" in r and norm_text(r["item"]).replace(" ", "") not in txt.replace(" ", ""):
            bad.append(f"item={r['item']}")
        (rej if bad else ok).append(r if not bad else {**r, "_bad": bad})
    if rej:
        out = settings.outputs_dir / "registry_rejects.tsv"
        new = not out.exists()
        with out.open("a") as f:
            if new:
                f.write("kind\tsrc_doc\tsrc_page\tbad\trow\n")
            for r in rej:
                f.write(f"{kind}\t{r['src_doc']}\t{r['src_page']}\t{','.join(r['_bad'])}\t{r.get('row_text') or r.get('raw') or ''}\n")
    return ok, rej
