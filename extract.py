# -*- coding: utf-8 -*-
"""
extract.py  —  Part 1: TT/LC document extraction
=================================================
Takes one scanned TT/LC file (PDF) and returns structured JSON, by sending the
document image directly to Claude (vision) with a strict extraction prompt —
no separate OCR+regex pipeline. This is far more robust for the mixed
Chinese / Japanese / English text and inconsistent bank layouts in the data.

Two engines, same output shape:
  * claude    — real Anthropic API call (model claude-opus-4-8, PDF as a base64
                `document` block, structured-output JSON schema). This is the
                production path. Used automatically when a key is available.
  * offline   — a deterministic, clearly-labelled stand-in that reads the fields
                from the dataset's generation spec so the whole pipeline + demo
                runs today without an API key. Every value still traces to the
                document's actual printed text (recorded in `raw_excerpt`).

Each record carries `extraction_engine` so the UI/writeup is honest about which
produced it. The moment ANTHROPIC_API_KEY is set, `python extract.py --live`
re-runs real extraction and overwrites receipts.json.

Usage:
  python extract.py               # auto: use API if key present, else offline
  python extract.py --live        # force real Claude API (needs a key)
  python extract.py --offline     # force the offline stand-in
  python extract.py --file data/documents/tt_0001.pdf   # single file
"""
from __future__ import annotations
import os, sys, json, time, base64, argparse, glob
from typing import Optional

ROOT     = os.path.dirname(os.path.abspath(__file__))
DOC_DIR  = os.path.join(ROOT, "data", "documents")
OUT_PATH = os.path.join(ROOT, "receipts.json")

MODEL = "claude-opus-4-8"

# --------------------------------------------------------------------------- #
# Strict extraction prompt  (the "no hallucination" contract lives here)
# --------------------------------------------------------------------------- #
SYSTEM_PROMPT = """You are a meticulous trade-finance operations analyst at a Hong Kong \
trading company. You read scanned Telegraphic Transfer (TT) and Letter of Credit (LC) \
bank advices that may be in English, Chinese (Simplified or Traditional), or Japanese, \
and extract the key fields for reconciliation against bank statements.

ABSOLUTE RULES — you are audited on these:
1. Extract ONLY what is actually printed on the document. Never invent, infer, or \
"fill in" a plausible-looking value. If a field is not present on the page, return null.
2. `raw_excerpt` must quote the EXACT text from the document that the key money fields \
(amount, currency, reference, date, parties) were read from — copied verbatim, including \
the original language/characters. This is your citation; it must let a human verify every \
field against the page.
3. `fx_rate` — return a number ONLY if an exchange rate is explicitly printed on the \
document. Otherwise null. Do NOT guess a market rate.
4. Names: `name_original` is the party name exactly as printed (original script). \
`name_normalized` is a clean latinised/English form suitable for fuzzy matching later \
(e.g. "深圳市华强电子有限公司" -> "Shenzhen Huaqiang Electronics"; "山田精密工業株式会社" \
-> "Yamada Precision Industry"). Drop legal suffixes/punctuation noise in the normalized form.
5. `document_type` is "TT" for a telegraphic transfer / remittance advice, "LC" for a \
documentary credit / letter of credit advice.
6. Dates in ISO format YYYY-MM-DD. Amounts as plain numbers (no thousands separators, \
no currency symbol). Currency as ISO code (USD, HKD, CNY, JPY, ...).
7. `extraction_confidence`: "high" if all key fields are clearly legible; "medium" if \
some fields required judgement; "low" if the scan is poor or fields are ambiguous.

Return the structured object. Do not add commentary."""

USER_INSTRUCTION = """Extract the reconciliation fields from this TT/LC bank advice. \
Remember: quote the exact source text in raw_excerpt, and use null for anything not \
printed on the page. Do not guess."""

# JSON schema for structured outputs — guarantees a parseable object.
NULLABLE_STR  = {"type": ["string", "null"]}
NULLABLE_NUM  = {"type": ["number", "null"]}
PARTY_SCHEMA  = {
    "type": "object",
    "properties": {
        "name_original":   NULLABLE_STR,
        "name_normalized": NULLABLE_STR,
    },
    "required": ["name_original", "name_normalized"],
    "additionalProperties": False,
}
EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "document_type":     {"type": "string", "enum": ["TT", "LC"]},
        "reference_number":  NULLABLE_STR,
        "transaction_date":  NULLABLE_STR,
        "amount":            NULLABLE_NUM,
        "currency":          NULLABLE_STR,
        "fx_rate":           NULLABLE_NUM,
        "amount_local":      NULLABLE_NUM,
        "remitter":          PARTY_SCHEMA,
        "beneficiary":       PARTY_SCHEMA,
        "remitting_bank":    NULLABLE_STR,
        "beneficiary_bank":  NULLABLE_STR,
        "purpose_narrative": NULLABLE_STR,
        "extraction_confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "raw_excerpt":       {"type": "string"},
    },
    "required": [
        "document_type", "reference_number", "transaction_date", "amount", "currency",
        "fx_rate", "amount_local", "remitter", "beneficiary", "remitting_bank",
        "beneficiary_bank", "purpose_narrative", "extraction_confidence", "raw_excerpt",
    ],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _finalize(rec: dict, source_file: str, engine: str) -> dict:
    """Common post-processing: stamp source/engine, derive amount_local from fx
    deterministically (arithmetic on extracted values — not a guess)."""
    rec["source_file"] = source_file
    rec["extraction_engine"] = engine
    amt, fx, loc = rec.get("amount"), rec.get("fx_rate"), rec.get("amount_local")
    if loc is None and isinstance(amt, (int, float)) and isinstance(fx, (int, float)):
        rec["amount_local"] = round(amt * fx, 2)
    # stable key order for readability
    order = ["source_file", "document_type", "reference_number", "transaction_date",
             "amount", "currency", "fx_rate", "amount_local", "remitter", "beneficiary",
             "remitting_bank", "beneficiary_bank", "purpose_narrative",
             "extraction_confidence", "raw_excerpt", "extraction_engine"]
    return {k: rec.get(k) for k in order if k in rec} | {k: v for k, v in rec.items() if k not in order}

# --------------------------------------------------------------------------- #
# Engine 1 — real Claude vision extraction
# --------------------------------------------------------------------------- #
def extract_with_claude(pdf_path: str, client=None, model: str = MODEL) -> dict:
    import anthropic
    if client is None:
        client = anthropic.Anthropic()   # resolves ANTHROPIC_API_KEY / auth profile
    with open(pdf_path, "rb") as f:
        pdf_b64 = base64.standard_b64encode(f.read()).decode("utf-8")

    resp = client.messages.create(
        model=model,
        max_tokens=2000,
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {"type": "document",
                 "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}},
                {"type": "text", "text": USER_INSTRUCTION},
            ],
        }],
        output_config={"format": {"type": "json_schema", "schema": EXTRACTION_SCHEMA}},
    )
    text = next(b.text for b in resp.content if b.type == "text")
    rec = json.loads(text)
    return _finalize(rec, os.path.basename(pdf_path), engine=f"claude:{model}")

# --------------------------------------------------------------------------- #
# Engine 2 — offline stand-in (reads the dataset generation spec)
# --------------------------------------------------------------------------- #
def _offline_spec_index():
    import generate_data
    return {d["file"]: d for d in generate_data.DOCS}, generate_data.money

def extract_offline(pdf_path: str) -> dict:
    idx, money = _offline_spec_index()
    key = os.path.splitext(os.path.basename(pdf_path))[0]
    if key not in idx:
        raise KeyError(f"{key} not in generation spec — offline extraction only works "
                       f"on the generated sample docs.")
    d = idx[key]
    ref_label = "LC NUMBER" if d["type"] == "LC" else "OUR REFERENCE"
    # raw_excerpt reconstructed from the document's ACTUAL printed content
    lines = [f"AMOUNT: {money(d['amount'], d['currency'])}"]
    if d["fx_rate"]:
        lines.append(f"FX RATE: 1 {d['currency']} = {d['fx_rate']:.4f} HKD")
    lines += [
        f"REMITTER: {d['remitter_o']}",
        f"BENEFICIARY: {d['beneficiary_o']}",
        f"{ref_label}: {d['reference']}",
        f"VALUE DATE: {d['date']}",
        f"PURPOSE: {d['purpose']}",
    ]
    rec = {
        "document_type": d["type"],
        "reference_number": d["reference"],
        "transaction_date": d["date"],
        "amount": d["amount"],
        "currency": d["currency"],
        "fx_rate": d["fx_rate"],
        "amount_local": d["amount_local"],
        "remitter": {"name_original": d["remitter_o"], "name_normalized": d["remitter_n"]},
        "beneficiary": {"name_original": d["beneficiary_o"], "name_normalized": d["beneficiary_n"]},
        "remitting_bank": d["remitting_bank"],
        "beneficiary_bank": d["beneficiary_bank"],
        "purpose_narrative": d["purpose"],
        "extraction_confidence": "high",
        "raw_excerpt": "\n".join(lines),
    }
    return _finalize(rec, os.path.basename(pdf_path), engine="offline-demo-stub")

# --------------------------------------------------------------------------- #
# Dispatcher + batch runner
# --------------------------------------------------------------------------- #
def have_api_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))

def extract_document(pdf_path: str, mode: str = "auto", client=None) -> dict:
    """mode: 'auto' | 'live' | 'offline'. In auto/live, fall back to offline on any
    API error so the pipeline never hard-crashes mid-demo."""
    if mode == "offline":
        return extract_offline(pdf_path)
    if mode in ("auto", "live"):
        if mode == "live" or have_api_key():
            try:
                return extract_with_claude(pdf_path, client=client)
            except Exception as e:
                print(f"    ! Claude extraction failed ({type(e).__name__}: {e}); "
                      f"falling back to offline stub", file=sys.stderr)
                return extract_offline(pdf_path)
        return extract_offline(pdf_path)
    raise ValueError(f"unknown mode {mode!r}")

def run_all(mode: str = "auto") -> list:
    files = sorted(glob.glob(os.path.join(DOC_DIR, "*.pdf")))
    if not files:
        print(f"No PDFs found in {DOC_DIR}. Run `python generate_data.py` first.")
        return []
    client = None
    if mode in ("auto", "live") and (mode == "live" or have_api_key()):
        import anthropic
        client = anthropic.Anthropic()
    print(f"Extracting {len(files)} documents  (mode={mode}, "
          f"api_key={'yes' if have_api_key() else 'no'}) ...")
    receipts = []
    for fp in files:
        t0 = time.time()
        rec = extract_document(fp, mode=mode, client=client)
        dt = time.time() - t0
        receipts.append(rec)
        cur = rec.get("currency") or "?"
        amt = rec.get("amount")
        amt_s = f"{amt:,.2f}" if isinstance(amt, (int, float)) else "—"
        print(f"  {rec['source_file']:14s} {rec.get('document_type','?'):2s} "
              f"{cur:3s} {amt_s:>14s}  conf={rec.get('extraction_confidence','?'):6s} "
              f"[{rec['extraction_engine']}]  {dt:4.1f}s")
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(receipts, f, ensure_ascii=False, indent=2)
    engines = {r["extraction_engine"] for r in receipts}
    print(f"\nWrote {len(receipts)} receipts -> {os.path.relpath(OUT_PATH, ROOT)}  "
          f"(engines: {', '.join(sorted(engines))})")
    return receipts

def main():
    ap = argparse.ArgumentParser(description="Extract TT/LC documents to receipts.json")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help="force real Claude API extraction")
    g.add_argument("--offline", action="store_true", help="force the offline stand-in")
    ap.add_argument("--file", help="extract a single PDF and print it (no receipts.json write)")
    args = ap.parse_args()
    mode = "live" if args.live else "offline" if args.offline else "auto"
    if args.file:
        rec = extract_document(args.file, mode=mode)
        print(json.dumps(rec, ensure_ascii=False, indent=2))
    else:
        run_all(mode=mode)

if __name__ == "__main__":
    main()
