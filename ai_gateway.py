# -*- coding: utf-8 -*-
"""
ai_gateway.py  —  inference-gateway integration (OpenAI-compatible)
===================================================================
Wraps the user's inference gateway (base_url + key from .env) for the AI
features layered on top of the deterministic pipeline:

  * locate_fields(png)     — vision: where each key field sits on the page
                             (normalized bounding boxes) → drives the red boxes.
  * explain_discrepancy()  — text: a plain-English hypothesis for WHY a receipt
                             didn't reconcile ("tracking the unmatched data").
  * compare_documents()    — field-level TT↔LC cross-check + narrative.

Model: `gemini-3.5-flash` by default (the gateway also serves gemini-pro,
claude-*, kimi, qwen). Everything degrades gracefully to a deterministic result
if the gateway is unreachable, so the demo never hard-fails.

Results are cached to data/ so the demo is instant and offline-repeatable after
the first run.
"""
from __future__ import annotations
import os, io, json, base64, re
from typing import Optional

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
BOX_CACHE  = os.path.join(DATA, "field_boxes.json")
SUG_CACHE  = os.path.join(DATA, "ai_suggestions.json")

VISION_MODEL = os.environ.get("RECON_AI_MODEL", "gemini-3.5-flash")
TEXT_MODEL   = os.environ.get("RECON_AI_MODEL", "gemini-3.5-flash")

FIELDS = ["amount", "transaction_date", "reference_number", "beneficiary", "remitter"]

# --------------------------------------------------------------------------- #
# config / client
# --------------------------------------------------------------------------- #
def _load_env():
    cfg = {"OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY"),
           "OPENAI_BASE_URL": os.environ.get("OPENAI_BASE_URL")}
    envp = os.path.join(ROOT, ".env")
    if os.path.exists(envp):
        for line in open(envp, encoding="utf-8"):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                cfg.setdefault(k.strip(), None)
                if not cfg.get(k.strip()):
                    cfg[k.strip()] = v.strip()
    return cfg

_CLIENT = None
def _client():
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    cfg = _load_env()
    if not cfg.get("OPENAI_API_KEY"):
        return None
    try:
        from openai import OpenAI
        _CLIENT = OpenAI(api_key=cfg["OPENAI_API_KEY"],
                         base_url=cfg.get("OPENAI_BASE_URL"))
        return _CLIENT
    except Exception:
        return None

def gateway_available() -> bool:
    return _client() is not None

def _load_json(path):
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}

def _save_json(path, obj):
    json.dump(obj, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

def _extract_json(text: str):
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None

def _img_data_url(png_path: str, max_side: int = 1100) -> str:
    from PIL import Image
    im = Image.open(png_path).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

# --------------------------------------------------------------------------- #
# vision: locate fields  ->  {field: [x0,y0,x1,y1] in 0-1000, or None}
# --------------------------------------------------------------------------- #
LOCATE_PROMPT = (
    "This is a scanned bank telegraphic-transfer (TT) or letter-of-credit (LC) "
    "advice. For each field below, return the bounding box of its VALUE text "
    "(the data, not the printed label) as [ymin, xmin, ymax, xmax] normalized to a "
    "0-1000 scale (Gemini box format) relative to the full image. Box tightly around "
    "the value. Use null if the field is not visible.\n"
    "Fields: amount (the money figure), transaction_date (value/settlement date), "
    "reference_number (our reference / LC number), beneficiary (payee / 收款人 name), "
    "remitter (payer / 匯款人 name).\n"
    'Return ONLY JSON: {"amount": [..]|null, "transaction_date": [..]|null, '
    '"reference_number": [..]|null, "beneficiary": [..]|null, "remitter": [..]|null}'
)

def locate_fields(png_path: str, force: bool = False) -> dict:
    key = os.path.basename(png_path)
    cache = _load_json(BOX_CACHE)
    if not force and key in cache:
        return cache[key]
    client = _client()
    if client is None:
        return {}
    try:
        resp = client.chat.completions.create(
            model=VISION_MODEL, max_tokens=1500, temperature=0,
            messages=[{"role": "user", "content": [
                {"type": "text", "text": LOCATE_PROMPT},
                {"type": "image_url", "image_url": {"url": _img_data_url(png_path)}},
            ]}],
        )
        data = _extract_json(resp.choices[0].message.content) or {}
    except Exception as e:
        print(f"    ! locate_fields failed for {key}: {type(e).__name__}: {e}")
        return {}
    # keep only sane 4-number boxes
    out = {}
    for f in FIELDS:
        v = data.get(f)
        if isinstance(v, list) and len(v) == 4 and all(isinstance(n, (int, float)) for n in v):
            out[f] = [float(n) for n in v]
        else:
            out[f] = None
    cache[key] = out
    _save_json(BOX_CACHE, cache)
    return out

# --------------------------------------------------------------------------- #
# vision: extract fields from an uploaded document (for the cross-check upload path)
# --------------------------------------------------------------------------- #
EXTRACT_PROMPT = (
    "Extract the key fields from this scanned TT/LC bank advice. Return ONLY JSON "
    "with keys: document_type ('TT' or 'LC'), reference_number, transaction_date "
    "(YYYY-MM-DD), amount (number, no separators), currency (ISO code), "
    "beneficiary {name_original, name_normalized}, remitter {name_original, "
    "name_normalized}, purpose_narrative. Use null for anything not printed. "
    "name_normalized = clean latinised English name for matching."
)

def extract_fields(png_path: str) -> Optional[dict]:
    client = _client()
    if client is None:
        return None
    try:
        resp = client.chat.completions.create(
            model=VISION_MODEL, max_tokens=1500, temperature=0,
            messages=[{"role": "user", "content": [
                {"type": "text", "text": EXTRACT_PROMPT},
                {"type": "image_url", "image_url": {"url": _img_data_url(png_path)}},
            ]}],
        )
        data = _extract_json(resp.choices[0].message.content)
    except Exception as e:
        print(f"    ! extract_fields failed: {type(e).__name__}: {e}")
        return None
    if not data:
        return None
    data["source_file"] = os.path.basename(png_path).replace(".png", ".pdf")
    data["extraction_engine"] = f"gateway:{VISION_MODEL}"
    data.setdefault("extraction_confidence", "medium")
    for p in ("beneficiary", "remitter"):
        if not isinstance(data.get(p), dict):
            data[p] = {"name_original": data.get(p), "name_normalized": data.get(p)}
    return data

# --------------------------------------------------------------------------- #
# text: explain WHY it didn't reconcile
# --------------------------------------------------------------------------- #
def explain_discrepancy(receipt: dict, reco: dict, force: bool = False) -> Optional[str]:
    rid = reco.get("receipt_id")
    cache = _load_json(SUG_CACHE)
    if not force and rid in cache:
        return cache[rid]
    client = _client()
    if client is None:
        return None
    bl = (reco.get("evidence") or {}).get("bank_line", {})
    prompt = (
        "You are a trade-finance reconciliation assistant. A scanned "
        f"{receipt.get('document_type')} document did not cleanly match the bank feed.\n\n"
        f"DOCUMENT: amount {receipt.get('currency')} {receipt.get('amount')}, "
        f"date {receipt.get('transaction_date')}, ref {receipt.get('reference_number')}, "
        f"counterparty {reco.get('counterparty')}, fx_rate {receipt.get('fx_rate')}.\n"
        f"BEST BANK LINE: {bl.get('currency')} {bl.get('amount')} on {bl.get('date')}, "
        f"'{bl.get('counterparty')}' (ref {(reco.get('evidence',{}).get('reference',{}) or {}).get('bank')}).\n"
        f"STATUS: {reco.get('status')}. SYSTEM REASON: {reco.get('reason')}\n\n"
        "In ONE or TWO short sentences, give the most likely real-world CAUSE of the "
        "discrepancy (e.g. bank charge deducted, FX difference, processing delay, wrong "
        "counterparty) and the recommended action. Be concrete and reference the actual "
        "numbers. No preamble."
    )
    try:
        resp = client.chat.completions.create(
            model=TEXT_MODEL, max_tokens=2200, temperature=0.2,
            messages=[{"role": "user", "content": prompt}],
        )
        txt = (resp.choices[0].message.content or "").strip()
    except Exception as e:
        print(f"    ! explain_discrepancy failed for {rid}: {type(e).__name__}: {e}")
        return None
    if not txt:
        return None
    cache[rid] = txt
    _save_json(SUG_CACHE, cache)
    return txt

# --------------------------------------------------------------------------- #
# TT <-> LC document cross-check (deterministic diff + AI narrative)
# --------------------------------------------------------------------------- #
def _norm_amt(x):
    try:
        return round(float(x), 2)
    except Exception:
        return None

def compare_documents(a: dict, b: dict) -> dict:
    """Field-level cross-check between two extracted documents (e.g. a TT and its LC)."""
    from rapidfuzz import fuzz
    checks = []
    def add(field, va, vb, ok, note):
        checks.append({"field": field, "a": va, "b": vb, "match": ok, "note": note})

    # amount + currency
    aa, ba = _norm_amt(a.get("amount")), _norm_amt(b.get("amount"))
    if aa is not None and ba is not None:
        pct = abs(aa - ba) / max(aa, 1e-9)
        add("amount", f"{a.get('currency')} {aa:,.2f}", f"{b.get('currency')} {ba:,.2f}",
            pct <= 0.005 and a.get("currency") == b.get("currency"),
            "exact" if pct <= 0.005 else f"{pct*100:.1f}% apart")
    if a.get("currency") and b.get("currency"):
        add("currency", a.get("currency"), b.get("currency"),
            a.get("currency") == b.get("currency"), "")
    # reference / LC number
    ra = re.sub(r"[^0-9A-Za-z]", "", str(a.get("reference_number") or "")).upper()
    rb = re.sub(r"[^0-9A-Za-z]", "", str(b.get("reference_number") or "")).upper()
    if ra or rb:
        ok = bool(ra and rb and (ra in rb or rb in ra))
        add("reference_number", a.get("reference_number"), b.get("reference_number"), ok, "")
    # beneficiary / remitter names (fuzzy)
    for f in ("beneficiary", "remitter"):
        na = (a.get(f) or {}).get("name_normalized") or (a.get(f) or {}).get("name_original")
        nb = (b.get(f) or {}).get("name_normalized") or (b.get(f) or {}).get("name_original")
        if na or nb:
            s = fuzz.token_set_ratio(str(na), str(nb)) / 100 if na and nb else 0.0
            add(f, na, nb, s >= 0.9, f"{s*100:.0f}% name similarity")
    mismatched = [c for c in checks if not c["match"]]

    narrative = None
    client = _client()
    if client is not None and mismatched:
        try:
            lines = "\n".join(f"- {c['field']}: doc A = {c['a']} | doc B = {c['b']} ({c['note']})"
                              for c in mismatched)
            resp = client.chat.completions.create(
                model=TEXT_MODEL, max_tokens=1200, temperature=0.2,
                messages=[{"role": "user", "content":
                    "Two trade-finance documents (a TT and its LC) are being cross-checked. "
                    f"These fields disagree:\n{lines}\n\nIn ONE or TWO sentences, state the risk "
                    "and the recommended action. Reference the actual values. No preamble."}],
            )
            narrative = (resp.choices[0].message.content or "").strip() or None
        except Exception:
            narrative = None
    return {"checks": checks, "mismatched_fields": [c["field"] for c in mismatched],
            "narrative": narrative}

# --------------------------------------------------------------------------- #
# which document fields to red-box for a given reconciliation result
# --------------------------------------------------------------------------- #
def mismatch_fields(reco: dict) -> list:
    """Map a reconciliation outcome to the document field(s) to highlight, each with a note."""
    ev = reco.get("evidence") or {}
    status = reco.get("status")
    if status == "Matched":
        return []
    reason = reco.get("reason", "")
    out = []
    amt = ev.get("amount", {})
    if status == "Unmatched":
        out.append(("amount", "no matching bank line found within tolerance"))
        out.append(("beneficiary", "counterparty not located in the bank feed"))
        return out
    # Flagged
    if "outside the ±7-day" in reason or "processing window" in reason:
        out.append(("transaction_date", "posted outside the 7-day settlement window"))
    if amt.get("pct") is not None and not amt.get("fx_explained") and amt["pct"] > 0.005:
        out.append(("amount", f"amount differs by {amt['pct']*100:.1f}% from the bank line"))
    if "both plausible" in reason or "unique match" in reason:
        out.append(("amount", "amount matches two different bank lines"))
        out.append(("remitter", "counterparty name is ambiguous between two payers"))
    if not out:   # generic flag — box the weakest signal we have
        nsc = ev.get("name", {}).get("score", 1)
        out.append(("amount" if amt.get("pct") else "beneficiary",
                    "field only partially agrees with the bank line"))
    # de-dup by field, keep first note
    seen, dedup = set(), []
    for f, n in out:
        if f not in seen:
            seen.add(f); dedup.append((f, n))
    return dedup
