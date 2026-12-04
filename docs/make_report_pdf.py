"""Render technical_report.md to TeamName_Report.pdf (A4) and print the page count.

uv run --with markdown python docs/make_report_pdf.py [--out TeamName_Report.pdf] [--chrome /path/to/chrome]

Markdown -> HTML (python-markdown, tables + fenced code) -> PDF with headless Chrome/Chromium. Relative image paths
(docs/architecture.svg) resolve against the repo root. Build-time tool only; nothing here runs in the product.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
CSS = """
@page { size: A4; margin: 14mm 15mm 14mm 15mm; }
body { font-family: Helvetica, Arial, sans-serif; font-size: 9.3pt; line-height: 1.32; color: #111; }
h1 { font-size: 16pt; margin: 0 0 6px; }
h2 { font-size: 12.5pt; margin: 12px 0 4px; border-bottom: 1px solid #bbb; padding-bottom: 2px; }
h3 { font-size: 10.5pt; margin: 9px 0 3px; }
p, ul, ol { margin: 3px 0 5px; }
li { margin: 1px 0; }
table { border-collapse: collapse; width: 100%; margin: 5px 0 7px; font-size: 8.2pt; page-break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 2px 4px; vertical-align: top; text-align: left; }
th { background: #f0f0f0; }
code { font-family: Menlo, Consolas, monospace; font-size: 8pt; background: #f4f4f4; padding: 0 2px; }
pre { background: #f4f4f4; padding: 5px 7px; font-size: 7.6pt; line-height: 1.25; white-space: pre-wrap; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
img { display: block; width: 100%; max-width: 100%; margin: 4px auto 6px; page-break-inside: avoid; }
a { color: #1a4f9c; text-decoration: none; }
"""

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "chromium", "chromium-browser",
]


def find_chrome(explicit: str | None) -> str:
    for c in ([explicit] if explicit else []) + CHROME_CANDIDATES:
        if c and (Path(c).exists() or shutil.which(c)):
            return c
    sys.exit("No Chrome/Chromium found; pass --chrome")


def page_count(pdf: Path) -> int:
    try:
        import pypdfium2 as pdfium  # project dependency
        return len(pdfium.PdfDocument(str(pdf)))
    except ImportError:
        return pdf.read_bytes().count(b"/Type /Page") - pdf.read_bytes().count(b"/Type /Pages")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(ROOT / "technical_report.md"))
    ap.add_argument("--out", default=str(ROOT / "TeamName_Report.pdf"))
    ap.add_argument("--chrome")
    ap.add_argument("--max-pages", type=int, default=6)
    a = ap.parse_args()

    body = markdown.markdown(Path(a.src).read_text(encoding="utf-8"), extensions=["tables", "fenced_code"])
    html = (f'<!DOCTYPE html><html><head><meta charset="utf-8"><base href="{ROOT.as_uri()}/">'
            f"<title>tiktik — helix_ai technical report</title><style>{CSS}</style></head><body>{body}</body></html>")
    with tempfile.TemporaryDirectory() as td:
        h = Path(td) / "report.html"
        h.write_text(html, encoding="utf-8")
        subprocess.run([find_chrome(a.chrome), "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        "--allow-file-access-from-files", f"--print-to-pdf={a.out}", h.as_uri()],
                       check=True, capture_output=True)
    n = page_count(Path(a.out))
    print(f"{a.out}: {n} pages (limit {a.max_pages})")
    if n > a.max_pages:
        sys.exit(1)


if __name__ == "__main__":
    main()
