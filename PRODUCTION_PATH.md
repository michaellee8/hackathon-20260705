# Production path — running this at Gainwise next quarter

Concrete steps to take the prototype from "works on the sample set" to "the finance
team uses it every day." No fluff.

## 1. Extraction accuracy improves with volume (human-in-the-loop)

The extractor already returns a per-field `raw_excerpt` citation and an
`extraction_confidence`. That makes a correction loop cheap to build:

- **Capture every human edit.** When a clerk fixes a field on a flagged item, store
  `(source_file, field, model_value, corrected_value, raw_excerpt)`. That log is
  gold — it is a growing, labelled eval set specific to Gainwise's own banks and
  suppliers.
- **Feed it back two ways:** (a) turn recurring corrections into a few
  **few-shot examples** in the extraction prompt (e.g. "宁波 branch prints the LC
  number in the bottom-right stamp"); (b) run the accumulated log as a **regression
  eval** on every prompt/model change so accuracy only moves up.
- **Route by confidence.** `high` → straight through; `medium`/`low` → clerk review.
  As the correction set grows, the share auto-cleared rises and review load falls.

No fine-tuning needed to start — prompt iteration + few-shot on real corrections
gets most of the way, and it's auditable.

## 2. Where it plugs into Gainwise's actual workflow

Today: clerk reads a scanned TT/LC → keys fields into Excel → eyeballs the bank
statement to confirm receipt. Drop-in replacement, minimal disruption:

1. **Ingest** — watch the existing shared drive / email inbox where scans already
   land (or a "drop TT here" folder). No new upload habit required.
2. **Extract → `receipts` table** — same fields they key today, now pre-filled with
   a citation and confidence.
3. **Pull the bank statement** — start with the same file they already export from
   HSBC/BOCHK (CSV/OFX/Excel). `load_statement.py` is the single remap point.
4. **Reconcile → write back to their Excel** — add three columns to the workbook
   they already live in: `status`, `matched_bank_ref`, `reason`. Green rows are
   done; amber rows are the clerk's worklist; red rows need chasing. The finance
   team keeps their spreadsheet; we just stop them from typing and eyeballing.

Phase 2 (optional): replace the Excel round-trip with a small database + the review
UI below, and expose read-only status to the sales team.

## 3. What the finance-team review UI needs

The demo's Reconciliation tab is the skeleton. For production add:

- **Approve / reject / re-assign** on each flagged item, one click, keyboard-friendly.
- **Edit-and-confirm** an extracted field inline (feeds the correction loop above).
- **Full audit trail** — who approved what, when, old vs new value, and the
  `raw_excerpt` + bank-line evidence frozen at decision time. Financial controls
  and external audit will ask for exactly this.
- **Immutable decision log** — never overwrite; append. Export to the auditors' format.
- **Bulk actions** for the common "12 identical supplier TTs" case.

## 4. Data security for financial documents

These are TT/LC scans + bank statements — treat as confidential financial PII.

- **Keep documents in Gainwise's tenant.** Anthropic's API does not train on API
  traffic; still, run through their own cloud account, TLS in transit, encrypted at
  rest, and set a short retention on any staging bucket.
- **Least privilege + secrets management** — `ANTHROPIC_API_KEY` in a secrets
  manager (not in code/env files), scoped keys, rotation. Access to the receipts /
  decisions store on a need-to-know basis.
- **PII minimization** — only the fields needed for reconciliation are extracted and
  stored; the raw scan can be referenced by pointer rather than copied around.
- **Zero-Data-Retention** with Anthropic can be arranged for the extraction calls if
  Gainwise's policy requires it.
- **On-prem / VPC option** — the pipeline is a few Python files; it can run entirely
  inside Gainwise's cloud VPC with only the model call egressing.

## 5. Rough cost per document

Extraction is one vision call per document. Reconciliation is local (free).
Approx tokens per TT/LC page: ~2,500 input (PDF page + prompt) + ~500 output JSON.

| Model            | $/1M in / out | ≈ cost / document |
|------------------|---------------|-------------------|
| Claude Opus 4.8  | $5 / $25      | **~$0.025**       |
| Claude Sonnet 5  | $3 / $15      | ~$0.015           |
| Claude Haiku 4.5 | $1 / $5       | ~$0.005           |

At a plausible Gainwise volume of **~500 TT/LC docs / month**: ~**$13/month** on
Opus, ~$8 on Sonnet, ~$3 on Haiku. Even at 2,000 docs/month it's ~$50/month on Opus.
The cost is rounding error next to the clerk-hours saved; start on Opus for accuracy,
drop to Sonnet/Haiku per-doc-type once the correction log shows it's safe.

## 6. Realistic next-quarter rollout

| Weeks | Milestone |
|-------|-----------|
| 1–2  | Get **real anonymized Gainwise TT/LC + one month of statements**. Point `load_statement.py` at their real export. Measure extraction accuracy on real docs; tune the prompt + add few-shot from the first corrections. |
| 3–4  | Wire ingest (shared drive / inbox watcher) and write-back into their existing Excel. Run **shadow mode**: pipeline produces status, clerk still works as usual, we compare. Tune thresholds (0.85 / 0.50) to Gainwise's risk appetite. |
| 5–7  | Build the review UI (approve/reject + audit trail + correction capture). Security review, secrets, access control. |
| 8–10 | **Pilot** with the finance team on live traffic, human approves every auto-match. Track auto-clear rate and false-match rate against their sign-off. |
| 11–13| Widen to full TT/LC volume; auto-clear high-confidence matches; clerks handle only the amber queue. Monthly accuracy review from the correction log. |

Exit criteria for "done": auto-clear rate high enough that the finance team spends
their time only on the genuinely ambiguous items — with a full audit trail behind
every automated decision.
