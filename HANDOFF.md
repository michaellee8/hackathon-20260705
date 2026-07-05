# HANDOFF — Gainwise TT/LC Parser + Reconciliation (ReconcileAI)

Last updated: 2026-07-05. Hackathon MVP for the **TT/LC parser + reconciliation**
track (Gainwise, a Hong Kong trading company). Working, browser-demoable.

---

## 1. What it does

1. **Extract** — a scanned TT (Telegraphic Transfer) or LC (Letter of Credit) advice
   is sent to a vision model; key fields come back as structured JSON with a
   `raw_excerpt` citation (multilingual: 中文 / 日本語 / English).
2. **Reconcile** — each document is scored against the bank statement on four
   explainable sub-scores → **Matched / Flagged / Unmatched** with a plain-English
   reason built from the actual compared numbers.
3. **Flag on the page (red boxes)** — for anything that doesn't cleanly match, the
   exact offending field is boxed in **red on the document image**, located by the
   vision model, with an AI-generated cause hypothesis.
4. **TT ↔ LC cross-check** — compare a payment (TT) against its Letter of Credit;
   fields that disagree (amount, beneficiary, LC number…) are red-boxed with a risk note.

Validated result on the sample set: **6 Matched / 3 Flagged / 1 Unmatched**,
**10/10 vs the answer key** on both status and matched bank line.

---

## 2. Run it

```bash
pip install -r requirements.txt          # (also needs: openai — installed for the gateway)

python generate_data.py                  # 10 multilingual TT/LC PDFs + bank statement + answer key
python extract.py                        # -> receipts.json   (offline stub; --live for real API)
python match.py                          # -> reconciliation.json / .csv
python generate_pair.py                  # -> data/pairs/  (the TT↔LC cross-check demo pair)
python prepare_ai.py                     # -> vision red-boxes + gemini cause notes (needs .env)

streamlit run app.py                     # demo at http://localhost:8501
```

`prepare_ai.py` and the live features need `.env` (see §4). Everything degrades
gracefully to the deterministic pipeline if the gateway is absent — the demo never
hard-fails.

---

## 3. File map

| File | Role |
|------|------|
| `generate_data.py` | Builds the synthetic multilingual dataset + bank statement + `ground_truth.json` |
| `generate_pair.py` | Builds one TT↔LC pair with planted mismatches (amount, beneficiary) → `data/pairs/` |
| `extract.py` | **Part 1** — Claude-vision extraction → `receipts.json` (+ offline stub) |
| `load_statement.py` | Maps the messy statement columns → normalized shape |
| `match.py` | **Part 2** — 4 sub-score reconciliation → `reconciliation.json`/`.csv` |
| `ai_gateway.py` | Inference-gateway integration: `locate_fields` (vision bbox), `explain_discrepancy`, `compare_documents`, `extract_fields`, `mismatch_fields` |
| `annotate.py` | Draws red discrepancy boxes on a document PNG |
| `prepare_ai.py` | Precomputes boxes + AI notes → `data/annotated/`, `data/ai_manifest.json` |
| `app.py` | Streamlit UI (Emerald & Ether design) — 3 pages |
| `data/` | `documents/*.pdf`, `documents_png/*.png`, `bank_statement.xlsx/.csv`, `ground_truth.json`, `field_boxes.json`, `ai_suggestions.json`, `ai_manifest.json`, `annotated/`, `pairs/` |
| `README.md`, `PRODUCTION_PATH.md`, `DEMO_SCRIPT.md` | Docs + rollout plan + 2-min video script |

---

## 4. AI gateway integration (⚠ secret handling)

- Config lives in **`.env`** (NOT committed — see `.gitignore`):
  `OPENAI_BASE_URL=https://model.service-inference.ai/v1` and `OPENAI_API_KEY=…`.
  It's an **OpenAI-compatible** gateway (use the `openai` SDK), not literally Google.
- Models available: `gemini-3.5-flash` (default), `gemini-3.1-pro-preview`,
  `claude-opus-4-8`, `claude-sonnet-4-6`, `kimi-k2.6`, `qwen3.7-plus`.
- **`gemini-3.5-flash` is a "thinking" model** — reasoning tokens consume `max_tokens`,
  so text calls use a generous budget (2200) to avoid mid-sentence truncation, and
  vision calls use 1500. If you see empty/cut answers, raise `max_tokens`.
- **Bounding boxes come back in Gemini-native `[ymin, xmin, ymax, xmax]`, 0–1000
  normalized** — `annotate.draw_boxes` interprets that order. The model sometimes
  ignores a requested `[x0,y0,x1,y1]`; we standardized on native and it's accurate.
- Results cache to `data/field_boxes.json` and `data/ai_suggestions.json` so the demo
  is instant/offline after the first run. Delete an entry + re-run `prepare_ai.py` to refresh.
- **Do not commit `.env`.** If this key is ever pushed, rotate it.

---

## 5. Reconciliation logic (in `match.py`)

Weighted sub-scores → one confidence:
- **reference 0.35** (exact / substring / numeric-core, ≥5 digits)
- **amount 0.30** (exact, or FX-to-HKD within 2%, else decays to 0 at an 8% gap)
- **name 0.20** (rapidfuzz; tries normalized AND original script vs bank text)
- **date 0.15** (1.0 same-day, gentle decay over the ±7-day window)

Key rule: **exact reference + exact amount floors confidence to 0.92** (`REF_CONFIRM`)
so abbreviated bank names ("YAMADA PRECISION IND CO LTD") can't veto a real match.
Decision: ≥0.85 clear & in-window → Matched; two candidates ≥0.70 within 0.20 → Flagged
(ambiguous); best posted >7 days out → Flagged (window); 0.50–0.85 → Flagged (review);
<0.50 → Unmatched. Every `reason` is generated from real compared values.

---

## 6. The 10 sample cases (why each is what it is)

| Doc | Lang | Expected | Tests |
|-----|------|----------|-------|
| tt_0001 | 日本語 | Matched | JP name normalization, 2-day lag |
| tt_0002 | 中文 | Matched | Chinese-only, strong ref |
| tt_0003 | EN | Matched | **FX**: USD doc settled as HKD @7.80 |
| tt_0004 | EN | **Flagged** | amount +3.1%, no FX on file (→ red box on amount) |
| lc_0005 | EN | Matched | LC + fuzzy name + 6-day lag |
| tt_0006 | 中文 | Matched | Chinese inbound |
| tt_0007 | 中文 | **Flagged** | two Kin Hing lines, ambiguous (→ 2 red boxes) |
| tt_0008 | EN | **Flagged** | ref+amount match but posted 14 days out (→ red box on date) |
| tt_0009 | EN | **Unmatched** | no bank line exists (→ 2 red boxes) |
| lc_0010 | 日本語 | Matched | import LC |
| **pairs/** tt_pair vs lc_pair | EN | cross-check | amount 108k vs 120k + beneficiary Trading vs Lighting |

---

## 7. Current verification status

- ✅ Pipeline runs clean end-to-end; **10/10 vs `ground_truth.json`**.
- ✅ Red boxes land pixel-accurately (verified visually on tt_0004 amount/ref/beneficiary
  and tt_0008 date).
- ✅ AI suggestions generated and complete for all 4 flagged/unmatched docs.
- ✅ TT↔LC cross-check flags both planted mismatches (amount + beneficiary).
- ✅ New Emerald UI **Dashboard** verified in-browser (4 stat cards, 10-row table,
  status chips, confidence bars, no errors).
- ⚠️ **Document Review** and **Cross-check** pages: data layer + no-error load verified,
  but a final visual click-through/screenshot of those two pages is the recommended
  next check (server was restarted right before this handoff).

---

## 8. Gotchas

- **Windows console is cp1252** — printing CJK to the terminal crashes. Use
  `PYTHONIOENCODING=utf-8` or `sys.stdout.reconfigure(encoding='utf-8')`. The
  Streamlit browser UI is unaffected.
- **Streamlit `st.dataframe` uses a canvas grid** — the Claude-Preview screenshot
  tool times out on it; verify via DOM (`preview_eval`) instead. The dashboard table
  is now hand-rendered HTML, so this only affects any remaining `st.dataframe` usage.
- Statement rows must be `.to_dict()` before truthiness checks (a pandas Series is
  ambiguous) — already handled in `app.py`.
- `.streamlit/config.toml` sets the theme; **restart** the server after changing it
  (hot-reload doesn't pick it up).

---

## 9. Suggested next steps

1. Click-through screenshot of Document Review + Cross-check for the demo video (§7).
2. Optionally route **live extraction** through the gateway's `claude-opus-4-8` (we now
   have a working key) so `extract.py --live` runs without a separate Anthropic key.
3. Wire the **real anonymized Gainwise files** when available: drop PDFs in
   `data/documents/`, point `load_statement.py` at their statement export — pipeline
   is unchanged (see `PRODUCTION_PATH.md`).
4. Approve/reject + audit-trail on flagged items (review-UI, see `PRODUCTION_PATH.md`).

---

## 10. A note on the data

The real anonymized Gainwise files were not provided, so `data/` is
**synthetic-but-realistic**, generated from an explicit spec and clearly labelled as
such in the UI. The pipeline consumes the real files unchanged.
