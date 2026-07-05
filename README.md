# Gainwise — TT / LC Parser + Reconciliation

Automates two manual finance steps for a Hong Kong trading company: reading scanned
**Telegraphic Transfer (TT)** and **Letter of Credit (LC)** documents, and reconciling
them against the bank statement. Multilingual (中文 / 日本語 / English), every field
and match decision traces back to the source (no hallucination).

```
scanned TT/LC PDF ──▶ Claude vision extraction ──▶ receipts.json
                                                        │
                        bank statement ──▶ normalized ──┤
                                                        ▼
                                    explainable scoring ──▶ Matched / Flagged / Unmatched
                                                        ▼
                                          reconciliation.json  +  Streamlit demo
```

## Quick start

```bash
pip install -r requirements.txt

python generate_data.py     # build the multilingual sample dataset (data/)
python extract.py           # PDFs -> receipts.json  (Claude API if key set, else offline stub)
python match.py             # receipts + statement -> reconciliation.json / .csv
streamlit run app.py        # open the demo at http://localhost:8501
```

Open **http://localhost:8501** — two tabs: **Extract** (source page + extracted JSON +
`raw_excerpt` citation) and **Reconciliation** (colour-coded table, filter to flagged,
row-detail with confidence sub-scores).

## Live Claude extraction vs offline

Extraction sends each PDF to **Claude vision** (`claude-opus-4-8`) with a strict prompt
and structured-output JSON schema — this is the production path.

- **With `ANTHROPIC_API_KEY` set:** `python extract.py --live` runs real extraction and
  overwrites `receipts.json`; the Extract tab gains a "Re-extract live" button.
- **Without a key:** the pipeline uses a clearly-labelled **offline stand-in**
  (`extraction_engine: offline-demo-stub`) so the whole demo runs today. Every value
  still traces to the document's actual printed text.

```bash
python extract.py            # auto: API if key present, else offline
python extract.py --live     # force real Claude API
python extract.py --offline  # force the offline stand-in
python extract.py --file data/documents/tt_0001.pdf   # single doc, prints JSON
```

## How matching works (explainable, not a black box)

Four weighted sub-scores → one confidence:

| Sub-score | Weight | What it checks |
|-----------|-------:|----------------|
| Reference | 0.35 | doc reference vs bank ref/remark (exact / substring / numeric core) |
| Amount    | 0.30 | exact, or FX-explained to HKD within 2%, else decays with the gap |
| Name      | 0.20 | fuzzy (rapidfuzz) of counterparty — normalized *and* original script |
| Date      | 0.15 | 1.0 same-day, gentle decay across the ±7-day processing window |

Decision: **≥0.85 & clear winner & in-window → Matched** · **0.50–0.85, or two close
candidates, or posted outside the window → Flagged** (with a plain-English reason built
from the actual compared values) · **<0.50 → Unmatched**. An exact bank-reference +
exact amount is treated as a near-certain confirmation.

## Files

| File | Purpose |
|------|---------|
| `generate_data.py` | Builds the realistic multilingual TT/LC dataset + bank statement + answer key |
| `extract.py` | Part 1 — Claude vision extraction → `receipts.json` (with offline stand-in) |
| `load_statement.py` | Maps the real statement's messy columns to a normalized shape |
| `match.py` | Part 2 — scoring + decision → `reconciliation.json` / `.csv` |
| `app.py` | Streamlit demo (Extract + Reconciliation tabs) |
| `data/` | `documents/*.pdf`, `bank_statement.xlsx/.csv`, `ground_truth.json` (answer key — never fed to the extractor) |
| `PRODUCTION_PATH.md` | What it takes to run this at Gainwise next quarter |
| `DEMO_SCRIPT.md` | Shot-by-shot 2-minute video script |

## A note on the data

The real anonymized Gainwise files weren't available, so `data/` is a **synthetic-but-realistic**
dataset generated from an explicit spec — 10 TT/LC docs (EN/中文/日本語), a 18-line
multi-currency HSBC-style statement, and deliberately tricky cases (FX gap, bank-charge
gap, ambiguous double match, out-of-window date, genuinely unmatched). Expected outcome:
**6 Matched / 3 Flagged / 1 Unmatched** — the pipeline reproduces this exactly and is
validated field-by-field against `data/ground_truth.json`. The same pipeline runs on the
real Gainwise files unchanged: drop them in `data/documents/` and point `load_statement.py`
at their statement export.
