"""Field Copilot project memory: local SQLite (data/field/project.sqlite, gitignored with all of data/).

Stores captured photos (path only; images stay in data/field/media), timestamps, confirmed product identities,
the active roof zone, question, answer and evidence of every turn. Ships one fictional demo project.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from ..config import settings

DB = settings.data_dir / "field" / "project.sqlite"
MEDIA = settings.data_dir / "field" / "media"
_lock = threading.Lock()

DEMO_PROJECT = {
    "id": "basel-roof-a", "name": "Basel Roof A", "demo": True,
    "note": "DEMO PROJECT — fictional roof for demonstration only; not a real building, not a design.",
}
DEMO_ZONES = [
    {"id": "A", "name": "Zone A", "substrate": "steel", "membrane": "PVC", "buildup_mm": 150,
     "label": "Steel deck · PVC membrane · 150 mm build-up"},
    {"id": "B", "name": "Zone B", "substrate": "concrete", "membrane": "TPO", "buildup_mm": 250,
     "label": "Concrete deck · TPO membrane · 250 mm build-up"},
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS project (id TEXT PRIMARY KEY, name TEXT, demo INT, note TEXT, active_zone TEXT);
CREATE TABLE IF NOT EXISTS zone (id TEXT, project_id TEXT, name TEXT, substrate TEXT, membrane TEXT, buildup_mm REAL,
                                 label TEXT, PRIMARY KEY (project_id, id));
CREATE TABLE IF NOT EXISTS capture (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, ts REAL, zone TEXT,
                                    image TEXT, ocr_text TEXT, decision TEXT, confirmed TEXT, codes TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS turn (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT, ts REAL, zone TEXT, lang TEXT,
                                 capture_id INT, question TEXT, resolved_question TEXT, references_json TEXT,
                                 answer TEXT, voice TEXT, outcome TEXT, confidence TEXT, citations TEXT, evidence TEXT,
                                 confirmed TEXT, timings TEXT, voice_url TEXT);
CREATE TABLE IF NOT EXISTS latency (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, turn_id INT, metric TEXT, ms REAL,
                                    source TEXT);
"""


def db(path: Path | None = None) -> sqlite3.Connection:
    p = path or DB
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM project WHERE id=?", (DEMO_PROJECT["id"],)).fetchone():
        con.execute("INSERT INTO project VALUES (?,?,?,?,?)", (DEMO_PROJECT["id"], DEMO_PROJECT["name"], 1,
                                                               DEMO_PROJECT["note"], "A"))
        for z in DEMO_ZONES:
            con.execute("INSERT INTO zone VALUES (?,?,?,?,?,?,?)", (z["id"], DEMO_PROJECT["id"], z["name"], z["substrate"],
                                                                   z["membrane"], z["buildup_mm"], z["label"]))
        con.commit()
    return con


class Memory:
    def __init__(self, path: Path | None = None, project_id: str = DEMO_PROJECT["id"]):
        self.con = db(path)
        self.pid = project_id

    # -- project / zones
    def project(self) -> dict:
        p = dict(self.con.execute("SELECT * FROM project WHERE id=?", (self.pid,)).fetchone())
        p["demo"] = bool(p["demo"])
        p["zones"] = [dict(z) for z in self.con.execute("SELECT * FROM zone WHERE project_id=? ORDER BY id", (self.pid,))]
        return p

    def zone(self, zid: str | None = None) -> dict:
        zid = zid or self.project()["active_zone"]
        r = self.con.execute("SELECT * FROM zone WHERE project_id=? AND id=?", (self.pid, zid)).fetchone()
        if not r:
            raise KeyError(f"unknown zone {zid}")
        return dict(r)

    def set_zone(self, zid: str) -> dict:
        self.zone(zid)
        with _lock:
            self.con.execute("UPDATE project SET active_zone=? WHERE id=?", (zid, self.pid))
            self.con.commit()
        return self.zone(zid)

    # -- captures
    def add_capture(self, image: str | None, ocr_text: str, decision: str, confirmed: list[dict], codes: list[str],
                    source: str, zone: str | None = None, ts: float | None = None) -> int:
        with _lock:
            cur = self.con.execute(
                "INSERT INTO capture (project_id, ts, zone, image, ocr_text, decision, confirmed, codes, source) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (self.pid, ts or time.time(), zone or self.project()["active_zone"], image, ocr_text, decision,
                 json.dumps(confirmed, ensure_ascii=False), json.dumps(codes), source))
            self.con.commit()
            return cur.lastrowid

    def captures(self, limit: int = 20) -> list[dict]:
        rows = self.con.execute("SELECT * FROM capture WHERE project_id=? ORDER BY id DESC LIMIT ?", (self.pid, limit))
        out = []
        for r in rows:
            d = dict(r)
            d["confirmed"] = json.loads(d["confirmed"] or "[]")
            d["codes"] = json.loads(d["codes"] or "[]")
            out.append(d)
        return out

    def confirmed_history(self) -> list[dict]:
        """Confirmed product identities, newest first, one entry per capture that confirmed something."""
        return [{"capture_id": c["id"], "ts": c["ts"], **c["confirmed"][0]} for c in self.captures(50) if c["confirmed"]]

    # -- turns
    def add_turn(self, **kw) -> int:
        cols = ["project_id", "ts", "zone", "lang", "capture_id", "question", "resolved_question", "references_json",
                "answer", "voice", "outcome", "confidence", "citations", "evidence", "confirmed", "timings", "voice_url"]
        kw = {"project_id": self.pid, "ts": time.time(), **kw}
        vals = [json.dumps(kw[c], ensure_ascii=False) if isinstance(kw.get(c), (list, dict)) else kw.get(c) for c in cols]
        with _lock:
            cur = self.con.execute(f"INSERT INTO turn ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            self.con.commit()
            return cur.lastrowid

    def update_turn(self, tid: int, **kw) -> None:
        with _lock:
            for k, v in kw.items():
                self.con.execute(f"UPDATE turn SET {k}=? WHERE id=?",
                                 (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v, tid))
            self.con.commit()

    def turns(self, limit: int = 20) -> list[dict]:
        out = []
        for r in self.con.execute("SELECT * FROM turn WHERE project_id=? ORDER BY id DESC LIMIT ?", (self.pid, limit)):
            d = dict(r)
            for k in ("references_json", "citations", "evidence", "confirmed", "timings"):
                d[k] = json.loads(d[k]) if d.get(k) else None
            out.append(d)
        return out

    # -- latency
    def add_latency(self, metric: str, ms: float, turn_id: int | None = None, source: str = "server") -> None:
        with _lock:
            self.con.execute("INSERT INTO latency (ts, turn_id, metric, ms, source) VALUES (?,?,?,?,?)",
                             (time.time(), turn_id, metric, ms, source))
            self.con.commit()

    def latency_summary(self) -> dict:
        out = {}
        for m in [r[0] for r in self.con.execute("SELECT DISTINCT metric FROM latency")]:
            v = sorted(r[0] for r in self.con.execute("SELECT ms FROM latency WHERE metric=?", (m,)))
            out[m] = {"n": len(v), "p50_ms": round(v[len(v) // 2]), "p95_ms": round(v[min(len(v) - 1, int(len(v) * 0.95))]),
                      "min_ms": round(v[0]), "max_ms": round(v[-1])}
        return out

    def reset(self) -> None:
        """Clear captures, turns and latency of the demo project (keeps project and zones)."""
        with _lock:
            for t in ("capture", "turn"):
                self.con.execute(f"DELETE FROM {t} WHERE project_id=?", (self.pid,))
            self.con.execute("DELETE FROM latency")
            self.con.execute("UPDATE project SET active_zone='A' WHERE id=?", (self.pid,))
            self.con.commit()
