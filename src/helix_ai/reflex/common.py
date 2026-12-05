"""Reflex: shared label space, decision mapping, encoders and head maths (used by train / predict / eval_reflex).

Decisions v2 (pre-retrieval only; "answerable from the documents" stays with the post-retrieval checks):
  intent               coarse, 8 classes: lookup | compare | select | install | policy_refusal (price / EAN /
                       commercial / design calculation) | out_of_scope | ask_back_needed | open
  needs_clarification  yes | no
  missing_slot         product_code | substrate | buildup_mm | membrane | none   ("none" unless clarification needed)
  risk_structural      yes | no: yes if the answer gives or depends on a load/holding value (pull-out, pull-through,
                       wind load), a length or clamping choice for a specific build-up, a suitability judgement for a
                       specific substrate, or a deviation from installation limits; no for product/combination lists,
                       tool use, tool electrical safety, warranty/disclaimer and spec values not tied to a build-up
  has_product_code     yes | no: names a registry product code, item or material number (system names such as
                       isoweld are not codes). The codes themselves always come from the registry, never this model.
route is NOT learned: route_of() computes it deterministically from the four learned decisions.
OLD_TO_COARSE maps the 19 fine-grained router intents (build.INTENTS) to the coarse ones.
"""
from __future__ import annotations

import os
import re

import numpy as np

from ..config import settings
from .build import INTENTS

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

MODEL_DIR = settings.data_dir / "models" / "reflex"
REFLEX_DATA = settings.data_dir / "reflex"
HEADS_FILE = MODEL_DIR / "reflex_heads.joblib"
SPLITS_FILE = MODEL_DIR / "splits.json"
ROWS_FILE = MODEL_DIR / "rows.jsonl"          # labelled rows + split (SFS-derived text: stays in data/)
HELDOUT_FILE = MODEL_DIR / "heldout.jsonl"    # v1 held-out set (kept for reference)
PRED_FILE = MODEL_DIR / "predictions.jsonl"   # per-row predictions of every system, written by train
LAYA_ID = "convaiinnovations/laya-multilingual"
BGE_ID = "BAAI/bge-m3"

INTENTS_V2 = ["lookup", "compare", "select", "install", "policy_refusal", "out_of_scope", "ask_back_needed", "open"]
SLOTS_V2 = ["none", "product_code", "substrate", "buildup_mm", "membrane"]
DECISIONS = ["intent", "needs_clarification", "missing_slot", "risk_structural", "has_product_code"]
LABELS = {
    "intent": INTENTS_V2,
    "needs_clarification": ["no", "yes"],
    "missing_slot": SLOTS_V2,
    "risk_structural": ["no", "yes"],
    "has_product_code": ["no", "yes"],
}
ROUTES = ["system0", "fast_8b", "main_70b"]

OLD_TO_COARSE = {
    "policy:price": "policy_refusal", "policy:ean": "policy_refusal", "policy:design": "policy_refusal",
    "policy:commercial": "policy_refusal", "out_of_scope": "out_of_scope", "clarify": "ask_back_needed",
    "false_premise": "lookup", "lookup_matno": "lookup", "lookup": "lookup", "pullthrough": "lookup",
    "not_intended": "lookup",  # "pull-out value of X in <substrate it is not made for>": a value lookup, structural
    "install": "install", "predrill": "install",
    "select": "select", "by_substrate": "select", "combinations": "select",
    "same_material": "compare", "compare": "compare", "open_question": "open",
}
OLD_STRUCTURAL = {"policy:design", "not_intended", "pullthrough", "select"}
OLD_SLOT = {"product_code": "product_code", "sleeve_code": "product_code", "fastener_code": "product_code",
            "fastening_system": "product_code", "substrate": "substrate", "buildup_mm": "buildup_mm",
            "membrane": "membrane"}
SLOT_PRIORITY = ["product_code", "membrane", "substrate", "buildup_mm"]
assert set(OLD_TO_COARSE) == set(INTENTS) and set(OLD_TO_COARSE.values()) == set(INTENTS_V2)

OUTCOMES = {"answer", "no_answer", "clarify"}
SUBSTRATES = {"steel", "timber", "concrete", "aerated_concrete", "critical", "none"}
LANGS = {"de", "en", "fr", "it"}


def yn(b) -> str:
    return "yes" if b else "no"


def labels_v2(intent: str, missing: list[str] | str | None = None, structural: bool = False,
              has_code: bool = False) -> dict:
    """Coarse decision dict. needs_clarification follows the intent; missing_slot is 'none' unless it is yes."""
    clar = intent == "ask_back_needed"
    miss = [missing] if isinstance(missing, str) else list(missing or [])
    slot = next((s for s in SLOT_PRIORITY if s in miss), "product_code" if clar else "none") if clar else "none"
    return {"intent": intent, "needs_clarification": yn(clar), "missing_slot": slot,
            "risk_structural": yn(structural), "has_product_code": yn(has_code)}


def coarse_from_old(intent: str, outcome: str, missing: list[str], substrate: str | None, has_code: bool) -> dict:
    """Fine-grained router label (old 70B teacher prompt or rule router) → v2 decisions."""
    ci = OLD_TO_COARSE.get(intent, "open")
    if outcome == "clarify" and ci not in ("policy_refusal", "out_of_scope"):
        ci = "ask_back_needed"
    return labels_v2(ci, [OLD_SLOT[m] for m in (missing or []) if m in OLD_SLOT],
                     intent in OLD_STRUCTURAL or substrate == "critical", has_code)


def route_of(d: dict) -> str:
    """Deterministic route from the learned decisions (proposal for the engine; not learned, not wired):
    refusals / out of scope / ask-back → system0 (templates, no retrieval); structural risk → main_70b (strongest model
    + verifier); a named product with lookup / install / select → fast_8b (registry facts phrased by the 8B);
    everything else → main_70b."""
    i = d["intent"]
    if i in ("policy_refusal", "out_of_scope", "ask_back_needed") or d.get("needs_clarification") == "yes":
        return "system0"
    if d.get("risk_structural") == "yes":
        return "main_70b"
    if i in ("lookup", "install", "select") and d.get("has_product_code") == "yes":
        return "fast_8b"
    return "main_70b"


def teacher_valid(t) -> tuple[dict | None, str]:
    """Old (v1) teacher schema. (label, status): valid | schema_echo (values valid, under "properties") | invalid:<why>."""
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
    if not isinstance(t.get("missing", []), list) or not all(isinstance(m, str) for m in t.get("missing") or []):
        return None, "invalid:missing"
    if not isinstance(t.get("product_codes", []), list) or not isinstance(t.get("material_numbers", []), list):
        return None, "invalid:lists"
    return t, status


def teacher_decisions(t: dict) -> dict:
    """Old-prompt 70B label → v2 decisions."""
    return coarse_from_old(t["intent"], t["outcome"], list(t.get("missing") or []), t.get("substrate"),
                           bool(t.get("product_codes") or t.get("material_numbers")))


def rule_decisions(r: dict) -> dict:
    """The rule router's stored label → v2 decisions."""
    intent = r["intent"] if r["intent"] in INTENTS else "open_question"
    return coarse_from_old(intent, "clarify" if intent == "clarify" else "answer", list(r.get("missing") or []),
                           r.get("substrate"), bool(r.get("codes") or r.get("matnos") or r.get("items")))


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
