"""Photos taken with the glasses' own capture button -> Helix chat.

The Wearables toolkit does not pass the capture button to apps: the photo goes to Meta AI, which imports it to the
phone (/sdcard/Download/Meta AI) when its gallery syncs. This watcher polls that folder over wireless debugging every
2 s; each NEW .jpg is pulled to data/field/media and posted to /api/field/capture (source=glasses), so it pops up in
the dashboard chat with the label read and the registry check. Videos are ignored. Existing files are skipped.

    uv run python scripts/glasses_photos.py [--server http://127.0.0.1:8001]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

ADB = os.environ.get("ADB", str(Path.home() / "Library/Android/sdk/platform-tools/adb"))
FOLDER = "/sdcard/Download/Meta AI"


def device() -> str | None:
    out = subprocess.run([ADB, "devices"], capture_output=True, text=True).stdout.splitlines()[1:]
    return next((l.split()[0] for l in out if l.strip().endswith("device")), None)


def listing(dev: str) -> list[str]:
    r = subprocess.run([ADB, "-s", dev, "shell", f'ls "{FOLDER}"'], capture_output=True, text=True, timeout=15)
    return [x.strip() for x in r.stdout.splitlines() if x.strip().lower().endswith((".jpg", ".jpeg"))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="http://127.0.0.1:8001")
    a = ap.parse_args()
    seen: set[str] | None = None
    while True:
        try:
            dev = device()
            if not dev:
                time.sleep(3)
                continue
            files = listing(dev)
            if seen is None:
                seen = set(files)
                print(f"{time.strftime('%H:%M:%S')} watching {FOLDER} ({len(files)} existing photos skipped)", flush=True)
            for f in sorted(set(files) - seen):
                seen.add(f)
                with tempfile.TemporaryDirectory() as td:
                    local = Path(td) / f
                    subprocess.run([ADB, "-s", dev, "pull", f"{FOLDER}/{f}", str(local)], capture_output=True, timeout=60)
                    if not local.exists():
                        continue
                    r = httpx.post(f"{a.server}/api/field/capture", data={"source": "glasses"},
                                   files={"image": (f, local.read_bytes(), "image/jpeg")}, timeout=60)
                    conf = (r.json().get("confirmed") or []) if r.status_code == 200 else []
                    print(f"{time.strftime('%H:%M:%S')} new glasses photo {f} -> chat (HTTP {r.status_code}); "
                          f"confirmed: {', '.join(c['item'] for c in conf) or 'no product code read'}", flush=True)
        except Exception as e:  # noqa: BLE001  (keep watching)
            print(f"{time.strftime('%H:%M:%S')} {e!r}"[:200], flush=True)
        time.sleep(2)


if __name__ == "__main__":
    main()
