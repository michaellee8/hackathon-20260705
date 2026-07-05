# 2-minute demo video — shot-by-shot script

Total ~120s. Screen-record `streamlit run app.py` at localhost:8501. Narration
lines are written to be read aloud verbatim. Keep the cursor deliberate.

---

### Shot 0 — Title / problem (0:00–0:12)  ·  ~12s
**On screen:** the app header, then the sidebar "How it works".
> "Gainwise's finance team reads scanned bank transfer and letter-of-credit
> documents by hand, keys them into Excel, then eyeballs the bank statement to
> confirm the money arrived. We automated both steps — and it works across
> Chinese, Japanese, and English."

---

### Shot 1 — A real scanned TT document (0:12–0:30)  ·  ~18s
**On screen:** Extract tab. From the dropdown pick **`tt_0001.pdf`** (the Japanese
Yamada TT). Let the scanned page fill the left column — show the letterhead, the
bank chop, the Japanese text.
> "Here's a raw telegraphic-transfer advice, exactly as it arrives — a scan, in
> Japanese, with a bank stamp. No clean data, no template."

---

### Shot 2 — Extraction with the citation visible (0:30–0:52)  ·  ~22s
**On screen:** slowly pan the right column — the extracted fields table (amount
JPY 5,200,000, reference, dates, remitter/beneficiary with the **normalized**
English name), then scroll to the amber **`raw_excerpt`** box.
> "Sent straight to Claude's vision model, it comes back structured: amount,
> currency, reference, both parties — and the Japanese company name normalized to
> English so we can match it later. Crucially, every extraction quotes the exact
> text it read from — this amber box. Nothing is invented; if a field isn't on the
> page, it returns null, never a guess."

*(If a key is set: click **"Re-extract this document live via Claude"** to prove it's
a live call, not a cache.)*

---

### Shot 3 — Auto-match with the confidence breakdown (0:52–1:18)  ·  ~26s
**On screen:** switch to the **Reconciliation** tab. Show the metrics row
(**6 Matched / 3 Flagged / 1 Unmatched**). In the detail selector pick a clean match,
e.g. **`tt_0003.pdf`** (the USD→HKD FX one). Show the green banner, the **Why** line,
the side-by-side Document-vs-Bank-line, and the **confidence breakdown** bars.
> "Now reconciliation. Each document is scored against the bank statement on four
> things anyone can follow — reference, amount, name, and date. This USD invoice was
> paid in Hong Kong dollars; the system recognized the exchange rate printed on the
> document explains the 327,600-dollar bank line exactly. Matched, 0.92 confidence —
> and here's the reason in plain English, built from the actual numbers it compared."

---

### Shot 4 — A tricky case, correctly flagged (1:18–1:48)  ·  ~30s
**On screen:** in the detail selector pick **`tt_0004.pdf`**. Show the amber
**Flagged** banner and read the reason. *(Optionally also flip to `tt_0007.pdf` — the
two Kin Hing lines — for the "two plausible matches" case.)*
> "And the one that matters: this payment is for thirty thousand US dollars, but the
> only bank line is thirty thousand nine-hundred-thirty — three-point-one percent
> more, with no exchange rate on the document to explain it. A human eye skims past
> that. The system won't auto-clear it: it's flagged for review, and it tells you
> exactly why — the amount is 3.1% off with no FX on file. Typos, bank charges, and
> FX gaps are caught, not missed."

---

### Shot 5 — Production path (1:48–2:00)  ·  ~12s
**On screen:** scroll the Reconciliation table (green/amber/red rows), or the
`PRODUCTION_PATH.md` heading.
> "Green rows are done; the team only touches the amber queue. It drops into their
> existing Excel workflow, every human correction makes extraction smarter, and at
> Gainwise's volume it runs for a few dollars a month. That's a full day of manual
> checking, gone — with an audit trail behind every decision."

---

## Filming tips
- Pre-load the app and click through once so Streamlit is warm (no first-load spinner on camera).
- The four sub-score bars in Shot 3 are the "not a black box" moment — linger on them.
- Best tricky example is `tt_0004` (amount 3.1% off). `tt_0007` (ambiguous double match)
  and `tt_0008` (posted 14 days out) are strong backups if you want a second beat.
- If you have an `ANTHROPIC_API_KEY`, do Shot 2's live re-extract on camera — it's the
  strongest proof the extraction is real.
