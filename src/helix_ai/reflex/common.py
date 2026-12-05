"""Reflex: shared label space, decision mapping, encoders and head maths (used by train / predict / eval_reflex).

Five pre-retrieval decisions, all derived from one router label (Apertus-70B teacher, the rule router or the student):
  intent        one of build.INTENTS (19 router intents)
  missing_slot  the slot a clarify question lacks most urgently (fixed priority, so the teacher's list order does not
                matter); "none" unless the outcome is clarify
  risk          structural_safety (wind load / fastener design, product on a substrate it is not made for, pull-through,
                fastener selection for a build-up, critical substrate) | policy (price, EAN, commercial, out of scope)
                | low
  route         system0 (no retrieval; registry / template) | fast_8b (deterministic intents) | main_70b, taken from
                the pipeline's own DETERMINISTIC / NO_RETRIEVAL sets
  products      yes | no: does the question name a product code, item or material number
                (the codes themselves always come from the registry alias table, never from this model)
"answerable from the documents" is deliberately NOT a decision: that stays with the post-retrieval checks.
"""
from __future__ import annotations

import os
import re

import numpy as np

from ..config import settings
from ..engine.pipeline import DETERMINISTIC, NO_RETRIEVAL
from .build import INTENTS

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

MODEL_DIR = settings.data_dir / "models" / "reflex"
HEADS_FILE = MODEL_DIR / "reflex_heads.joblib"
SPLITS_FILE = MODEL_DIR / "splits.json"
ROWS_FILE = MODEL_DIR / "rows.jsonl"          # labelled rows + split (SFS-derived text: stays in data/)
HELDOUT_FILE = MODEL_DIR / "heldout.jsonl"    # paraphrase / spoken / multilingual held-out set (data/)
PRED_FILE = MODEL_DIR / "predictions.jsonl"   # per-row predictions of every system, written by train
LAYA_ID = "convaiinnovations/laya-multilingual"
BGE_ID = "BAAI/bge-m3"

DECISIONS = ["intent", "missing_slot", "risk", "route", "products"]
SLOT_PRIORITY = ["product_code", "fastening_system", "sleeve_code", "fastener_code", "substrate", "buildup_mm"]
LABELS = {
    "intent": list(INTENTS),
    "missing_slot": ["none"] + SLOT_PRIORITY,
    "risk": ["low", "policy", "structural_safety"],
    "route": ["system0", "fast_8b", "main_70b"],
    "products": ["no", "yes"],
}
STRUCTURAL = {"policy:design", "not_intended", "pullthrough", "select"}
POLICY = {"policy:price", "policy:ean", "policy:commercial", "out_of_scope"}
OUTCOMES = {"answer", "no_answer", "clarify"}
SUBSTRATES = {"steel", "timber", "concrete", "aerated_concrete", "critical", "none"}
LANGS = {"de", "en", "fr", "it"}


def route_of(intent: str) -> str:
    if intent in NO_RETRIEVAL:
        return "system0"
    if intent in DETERMINISTIC:
        return "fast_8b"
    return "main_70b"


def risk_of(intent: str, substrate: str | None) -> str:
    if intent in STRUCTURAL or substrate == "critical":
        return "structural_safety"
    if intent in POLICY:
        return "policy"
    return "low"


def slot_of(outcome: str, missing: list[str]) -> str:
    if outcome != "clarify":
        return "none"
    return next((s for s in SLOT_PRIORITY if s in (missing or [])), "none")


def decisions(intent: str, outcome: str, missing: list[str], substrate: str | None, has_product: bool) -> dict:
    return {"intent": intent, "missing_slot": slot_of(outcome, missing), "risk": risk_of(intent, substrate),
            "route": route_of(intent), "products": "yes" if has_product else "no"}


def teacher_valid(t) -> tuple[dict | None, str]:
    """(label, status). status: valid | schema_echo (values valid, but returned under "properties") | invalid:<why>."""
    status = "valid"
    if isinstance(t, dict) and "intent" not in t and isinstance(t.get("properties"), dict):
        t, status = t["properties"], "schema_echo"
    if not isinstance(t, dict):
        return None, "invalid:not_json_object"
    for k in ("intent", "outcome", "substrate", "language"):
        if not isinstance(t.get(k), str):
            return None, f"invalid:{k}_type"
    if t.get("intent") not in INTENTS:
        return None, f"invalid:intent={t.get('intent')!r}"
    if t.get("outcome") not in OUTCOMES:
        return None, f"invalid:outcome={t.get('outcome')!r}"
    if t.get("substrate") not in SUBSTRATES:
        return None, f"invalid:substrate={t.get('substrate')!r}"
    if t.get("language") not in LANGS:
        return None, f"invalid:language={t.get('language')!r}"
    if not isinstance(t.get("missing", []), list) or not all(m in SLOT_PRIORITY for m in t.get("missing") or []):
        return None, "invalid:missing"
    if not isinstance(t.get("product_codes", []), list) or not isinstance(t.get("material_numbers", []), list):
        return None, "invalid:lists"
    return t, status


def teacher_decisions(t: dict) -> dict:
    return decisions(t["intent"], t["outcome"], list(t.get("missing") or []), t.get("substrate"),
                     bool(t.get("product_codes") or t.get("material_numbers")))


def rule_decisions(r: dict) -> dict:
    """The current rule router's stored label mapped into the same decision space."""
    intent = r["intent"] if r["intent"] in INTENTS else "open_question"
    outcome = "clarify" if intent == "clarify" else "answer"
    return decisions(intent, outcome, list(r.get("missing") or []), r.get("substrate"),
                     bool(r.get("codes") or r.get("matnos") or r.get("items")))


_MASK = re.compile(r"[A-Za-z]{0,8}[-\d][\w,.×x/-]*\d[\w,.×x/-]*|\b[A-Z]{2,}[\w-]*\b")


def mask(q: str, n: int = 110) -> str:
    """Product codes / numbers masked, for anything written outside data/."""
    s = _MASK.sub("‹code›", q)
    return (s[: n - 1] + "…") if len(s) > n else s


# ------------------------------------------------------------------ encoders

def pick_device(device: str | None) -> str:
    if device and device != "auto":
        return device
    import torch
    return "mps" if torch.backends.mps.is_available() else "cpu"


class Encoder:
    """Frozen sentence encoder, loaded once. name: laya | bge-m3. embed(list[str]) -> L2-normalised float32."""

    def __init__(self, name: str, device: str = "cpu"):
        self.name, self.device = name, device
        if name == "laya":
            import laya
            self.agent = laya.load(LAYA_ID, device=device, vegaml=False)
            self._fn = laya.embed_fn_from_agent(self.agent, max_length=128, batch_size=16)
        else:
            from sentence_transformers import SentenceTransformer
            self.agent = None
            self.model = SentenceTransformer(BGE_ID, device=device)
            if device != "cpu":
                self.model.half()
            self._fn = lambda texts: self.model.encode(list(texts), batch_size=16, normalize_embeddings=False,
                                                       show_progress_bar=False)

    def embed(self, texts) -> np.ndarray:
        v = np.asarray(self._fn(list(texts)), dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True).clip(1e-9)


# ------------------------------------------------------------------ heads

def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def head_logits(head: dict, X: np.ndarray) -> np.ndarray:
    z = X @ head["coef"].T + head["intercept"]
    if z.shape[1] == 1:  # binary LR: one logit column → 2-class softmax equal to sklearn's sigmoid
        z = np.hstack([np.zeros_like(z), z])
    return z


def head_proba(head: dict, X: np.ndarray, calibrated: bool = True) -> np.ndarray:
    """Probabilities over head['classes'] (label strings)."""
    if head.get("const"):
        return np.ones((len(X), 1))
    z = head_logits(head, X)
    return softmax(z / head["T"] if calibrated else z)


def ece(conf: np.ndarray, correct: np.ndarray, bins: int = 10) -> float:
    """Top-label expected calibration error, equal-width bins."""
    if len(conf) == 0:
        return float("nan")
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(conf, edges[1:-1]), 0, bins - 1)
    return float(sum(abs(conf[idx == b].mean() - correct[idx == b].mean()) * (idx == b).mean()
                     for b in range(bins) if (idx == b).any()))
