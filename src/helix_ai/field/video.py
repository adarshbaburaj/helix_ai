"""Build the HyperFrames demo animation from verified HELIX data (never on the spoken-answer path).

uv run python -m helix_ai.field.video [--zone B] [--out data/field/video]
then: cd data/field/video && npx hyperframes check --json && npx hyperframes render

Templates (committed, no SFS data): src/helix_ai/field/video_templates/. The generated project goes to data/field/video
(gitignored): it carries registry values and the official SFS render. Every value on screen comes from the registry
(variant rows, the build-up selection table) or the demo zone; the render is the official SFS image matched by file
name. No dimension, position or spacing is drawn that the data does not give: bars show build-up vs documented
clamping range only, both to the same scale.
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
from pathlib import Path

from ..config import settings
from ..engine import fr_images
from ..registry import tools as T
from .memory import DEMO_ZONES

TEMPLATES = Path(__file__).parent / "video_templates"


def _fmt(x) -> str:
    return (str(int(x)) if float(x).is_integer() else str(x).replace(".", ",")) if x is not None else "?"


def _doc(doc_id: str, page: int) -> str:
    m = T.doc_meta(doc_id) or {}
    return f"Source: {m.get('doc_title', doc_id)}, p. {page}"


def data_for_zone(zid: str) -> dict:
    z = next(z for z in DEMO_ZONES if z["id"] == zid)
    sel = T.select_for_buildup(z["substrate"], z["buildup_mm"])["data"]
    b = sel.get("best")
    if not b:
        raise SystemExit(f"no documented combination for zone {zid}: nothing to animate")
    fv = next((v for v in T.variants_raw(b["fastener_item"].split("×")[0]) if v["item"] == b["fastener_item"]), None)
    if not fv:
        raise SystemExit(f"{b['fastener_item']} not in the registry")
    sleeves = " / ".join(v["code"] for v in sel.get("sleeve_items", [])) or b["sleeve_type"]
    img = fr_images.match(z["substrate"], b["fastener_item"], b["sleeve_type"], z["buildup_mm"])
    return {
        "zone": z,
        "product": {"kicker": "Confirmed from the label (OCR + registry)", "item": fv["item"], "matno": fv["mat_no"],
                    "pu": f"{fv['packing_unit']} pcs", "length": f"{_fmt(fv['length_mm'])} mm",
                    "source": _doc(fv["src_doc"], fv["src_page"])},
        "selection": {"title": f"{z['name']}: what covers {_fmt(z['buildup_mm'])} mm?",
                      "zone": f"Basel Roof A (fictional demo) · {z['label']}",
                      "buildup_mm": z["buildup_mm"], "clamp_min_mm": b["clamp_min_mm"], "clamp_max_mm": b["clamp_max_mm"],
                      "buildup_text": f"{_fmt(z['buildup_mm'])} mm",
                      "clamp_text": f"{_fmt(b['clamp_min_mm'])}–{_fmt(b['clamp_max_mm'])} mm",
                      "parts": f"{b['fastener_item']} + sleeve {sleeves}, {_fmt(b['sleeve_length_mm'])} mm",
                      "source": _doc(b["src_doc"], b["src_page"])},
        "render": {"img": "assets/render.jpg", "title": f"{b['fastener_item'].split('×')[0]} + {sleeves}",
                   "caption": (img or {}).get("caption") or "no official render for this combination"},
        "render_file": str(fr_images.index()[img["name"]]) if img else None,
    }


def build(zid: str = "B", out: Path | None = None) -> Path:
    out = out or settings.data_dir / "field" / "video"
    d = data_for_zone(zid)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(TEMPLATES, out)
    (out / "assets").mkdir(exist_ok=True)
    gsap = settings.data_dir / "field" / "vendor" / "gsap.min.js"
    if not gsap.exists():
        raise SystemExit(f"missing {gsap}: run `npm pack gsap@3` and copy dist/gsap.min.js there (vendored, no CDN)")
    shutil.copy(gsap, out / "assets" / "gsap.min.js")
    if d["render_file"]:
        shutil.copy(d["render_file"], out / "assets" / "render.jpg")
    idx = (out / "index.html").read_text()
    for key in ("product", "selection", "render"):
        idx = idx.replace(f"'__{key.upper()}__'", "'" + html.escape(json.dumps(d[key], ensure_ascii=False), quote=False)
                          .replace("'", "&#39;") + "'")
    (out / "index.html").write_text(idx)
    (out / "helix_data.json").write_text(json.dumps({k: v for k, v in d.items() if k != "render_file"}, ensure_ascii=False,
                                                     indent=1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zone", default="B", choices=[z["id"] for z in DEMO_ZONES])
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    p = build(a.zone, a.out)
    print(f"HyperFrames project: {p}\n  cd {p} && npx hyperframes check --json && npx hyperframes render")


if __name__ == "__main__":
    main()
