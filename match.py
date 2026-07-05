# -*- coding: utf-8 -*-
"""
match.py  —  Part 2: reconciliation / matching
==============================================
For each extracted receipt, find candidate bank lines and score them on four
explainable sub-scores, combine into one confidence, and decide
Matched / Flagged / Unmatched. Every `reason` string is generated from the
actual compared numbers and text — never a canned template — which is what
"no hallucination" means for the match decision.

Scoring (simple, explainable weighted average — judges can follow it in 30s):
  reference  0.35   exact / substring / numeric-core match of the doc ref vs the
                    bank line's ref or remark (only counted when both exist)
  amount     0.30   exact = 1.0; cross-currency explained by the FX rate on file
                    within 2% = 1.0; otherwise decays with the unexplained gap
  name       0.20   rapidfuzz of the counterparty (normalized AND original script)
                    vs the bank line's counterparty text / full details
  date       0.15   1.0 same-day, gentle decay across the ±7-day processing window

Decision:
  * >= 0.85, single clear winner, within window  -> Matched
  * two candidates both strong (2nd >= 0.70, within 0.20) -> Flagged (ambiguous)
  * best posted outside the ±7-day window          -> Flagged (out of window)
  * 0.50–0.85                                       -> Flagged (needs review)
  * < 0.50                                          -> Unmatched

Outputs reconciliation.json and reconciliation.csv.
"""
from __future__ import annotations
import os, sys, json, datetime as dt
from rapidfuzz import fuzz
from load_statement import load_statement

ROOT = os.path.dirname(os.path.abspath(__file__))
RECEIPTS = os.path.join(ROOT, "receipts.json")

WEIGHTS = {"reference": 0.35, "amount": 0.30, "name": 0.20, "date": 0.15}
WINDOW_DAYS   = 7
GATHER_DAYS   = 30       # gather wider than the window so out-of-window cases surface
MATCH_TH      = 0.85
REVIEW_TH     = 0.50
AMBIG_2ND_TH  = 0.70
AMBIG_GAP     = 0.20
FX_TOL        = 0.02     # 2% FX tolerance
AMOUNT_DECAY  = 0.08     # amount score hits 0 at an 8% unexplained gap
REF_CONFIRM   = 0.92     # exact reference + exact amount => near-certain confirmation

# --------------------------------------------------------------------------- #
# small utilities
# --------------------------------------------------------------------------- #
def _parse_date(s):
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            continue
    return None

def _alnum(s: str) -> str:
    return "".join(ch for ch in str(s).upper() if ch.isalnum())

def _digits(s: str) -> str:
    return "".join(ch for ch in str(s) if ch.isdigit())

def _money(cur, amt):
    if amt is None:
        return f"{cur} —"
    return f"{cur} {amt:,.2f}"

def _fuzz(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return max(fuzz.token_set_ratio(a, b), fuzz.partial_ratio(a, b)) / 100.0

# --------------------------------------------------------------------------- #
# sub-scores
# --------------------------------------------------------------------------- #
def score_reference(receipt_ref, bank_ref, bank_details):
    """Returns (score or None). None = not applicable (no ref on one side)."""
    if not receipt_ref:
        return None
    targets = [t for t in (bank_ref, bank_details) if t]
    if not bank_ref:                # bank line carries no reference field at all
        # ref might still appear inside the free-text details
        if not bank_details:
            return None
    rn = _alnum(receipt_ref)
    rd = _digits(receipt_ref)
    best = 0.0
    for t in targets:
        tn, td = _alnum(t), _digits(t)
        if rn and (rn == tn or rn in tn or tn in rn):
            return 1.0
        if rd and len(rd) >= 5 and rd in td:      # matching numeric core of the ref
            return 1.0
        best = max(best, _fuzz(rn, tn))
    # if there was no dedicated bank ref field, treat a weak details hit as N/A
    if not bank_ref and best < 0.6:
        return None
    return best

def score_amount(receipt, bank):
    """Returns (score, explain dict)."""
    r_amt, r_cur = receipt.get("amount"), (receipt.get("currency") or "").upper()
    b_amt, b_cur = bank["amount"], bank["currency"]
    fx = receipt.get("fx_rate")
    ex = {"doc": _money(r_cur, r_amt), "bank": _money(b_cur, b_amt),
          "fx_explained": False, "pct": None}
    if r_amt is None or b_amt is None or r_amt == 0:
        return 0.0, ex
    if b_cur == r_cur:                                   # same currency
        pct = abs(b_amt - r_amt) / r_amt
        ex["pct"] = pct
        score = 1.0 if pct <= 0.005 else max(0.0, 1 - pct / AMOUNT_DECAY)
        return score, ex
    if fx and b_cur == "HKD":                            # cross-currency via FX on file
        expected = r_amt * fx
        pct = abs(b_amt - expected) / expected
        ex.update({"pct": pct, "fx_expected": _money("HKD", round(expected, 2)), "fx_rate": fx})
        if pct <= FX_TOL:
            ex["fx_explained"] = True
            return 1.0, ex
        return max(0.0, 1 - pct / AMOUNT_DECAY), ex
    return 0.0, ex                                       # currency mismatch, no FX

def score_date(receipt_date, bank_date):
    """Returns (score, gap_days or None). Gentle decay: 1.0 same-day -> 0.6 at 7d,
    then to 0 by 14d."""
    rd, bd = _parse_date(receipt_date), _parse_date(bank_date)
    if rd is None or bd is None:
        return 0.0, None
    gap = (bd - rd).days
    a = abs(gap)
    if a <= WINDOW_DAYS:
        return 1 - (a / WINDOW_DAYS) * 0.4, gap          # 1.0 -> 0.6
    if a <= 2 * WINDOW_DAYS:
        return max(0.0, 0.6 - (a - WINDOW_DAYS) / WINDOW_DAYS * 0.6), gap
    return 0.0, gap

def score_name(counterparty_norm, counterparty_orig, bank):
    """Best fuzzy score of either name form vs the bank counterparty / details."""
    targets = [bank.get("counterparty_text", ""), bank.get("details_full", "")]
    best, chosen = 0.0, ""
    for nm in (counterparty_norm, counterparty_orig):
        if not nm:
            continue
        for t in targets:
            s = _fuzz(nm, t)
            if s > best:
                best, chosen = s, t
    return best, chosen

# --------------------------------------------------------------------------- #
# direction / counterparty inference (from extracted fields only)
# --------------------------------------------------------------------------- #
def infer_flow(receipt):
    """Which party is the counterparty, and which bank direction we expect.
    If Gainwise is the remitter -> outgoing payment (bank DEBIT), match beneficiary.
    If Gainwise is the beneficiary -> incoming receipt (bank CREDIT), match remitter."""
    rem = receipt.get("remitter") or {}
    ben = receipt.get("beneficiary") or {}
    def is_gw(p):
        blob = f"{p.get('name_normalized','')} {p.get('name_original','')}".lower()
        return "gainwise" in blob or fuzz.partial_ratio("gainwise trading", blob) >= 85
    if is_gw(rem) and not is_gw(ben):
        return "OUT", "DR", ben          # we pay a supplier
    if is_gw(ben) and not is_gw(rem):
        return "IN", "CR", rem           # a customer pays us
    # fallback: assume outgoing, match beneficiary
    return "OUT", "DR", ben

# --------------------------------------------------------------------------- #
# scoring one (receipt, bank line) pair
# --------------------------------------------------------------------------- #
def score_pair(receipt, counterparty, bank):
    a_score, a_ex = score_amount(receipt, bank)
    d_score, gap  = score_date(receipt.get("transaction_date"), bank["date"])
    n_score, n_hit = score_name(counterparty.get("name_normalized"),
                                counterparty.get("name_original"), bank)
    r_score = score_reference(receipt.get("reference_number"),
                              bank.get("reference_text"), bank.get("details_full"))
    subs = {"amount": a_score, "date": d_score, "name": n_score}
    if r_score is not None:
        subs["reference"] = r_score
    # weighted average over applicable sub-scores
    wsum = sum(WEIGHTS[k] for k in subs)
    conf = sum(WEIGHTS[k] * v for k, v in subs.items()) / wsum if wsum else 0.0
    # A matching bank reference is a near-unique transaction id: an exact reference
    # AND an exact/FX-explained amount is a confirmation the (often abbreviated)
    # counterparty name shouldn't be able to veto. Floor the confidence.
    ref_confirmed = subs.get("reference") == 1.0 and a_score >= 0.9
    if ref_confirmed:
        conf = max(conf, REF_CONFIRM)
    return {
        "line_id": bank["line_id"],
        "confidence": round(conf, 4),
        "ref_confirmed": ref_confirmed,
        "subscores": {k: round(v, 3) for k, v in subs.items()},
        "gap_days": gap,
        "evidence": {
            "amount": a_ex,
            "name": {"score": round(n_score, 3), "matched_against": n_hit,
                     "counterparty_doc": counterparty.get("name_normalized")
                                          or counterparty.get("name_original")},
            "reference": {"doc": receipt.get("reference_number"),
                          "bank": bank.get("reference_text") or bank.get("details_full"),
                          "score": (None if r_score is None else round(r_score, 3))},
            "date": {"doc": receipt.get("transaction_date"), "bank": bank["date"],
                     "gap_days": gap},
            "bank_line": {"amount": bank["amount"], "currency": bank["currency"],
                          "direction": bank["direction"], "date": bank["date"],
                          "counterparty": bank.get("counterparty_text"),
                          "details": bank.get("details_full")},
        },
    }

# --------------------------------------------------------------------------- #
# reason-string generation (always from real compared values)
# --------------------------------------------------------------------------- #
def _fmt_bank(cand):
    bl = cand["evidence"]["bank_line"]
    return f"{_money(bl['currency'], bl['amount'])} on {bl['date']} ({bl['counterparty']})"

def build_reason(status, best, second, receipt, counterparty):
    if best is None:
        cur = receipt.get("currency") or "?"
        amt = receipt.get("amount")
        return (f"No bank line within ±{WINDOW_DAYS} days matches {cur} "
                f"~{amt:,.2f} for '{counterparty.get('name_normalized')}'."
                if amt is not None else "No candidate bank lines in tolerance.")
    ev = best["evidence"]
    amt_ex = ev["amount"]
    ns = ev["name"]["score"]
    gap = best["gap_days"]
    parts = []                                 # the agreeing signals, in plain English
    rs = ev["reference"]["score"]
    if rs == 1.0:
        parts.append(f"reference {ev['reference']['doc']} = bank {ev['reference']['bank']}")
    if amt_ex.get("fx_explained"):
        parts.append(f"amount {amt_ex['doc']} settles to {amt_ex['bank']} at the "
                     f"{amt_ex['fx_rate']} FX rate on file (exact)")
    elif amt_ex.get("pct") is not None and amt_ex["pct"] <= 0.005:
        parts.append(f"amount {amt_ex['doc']} matches exactly")
    if ns >= 0.6:                              # only cite the name when it actually agrees
        parts.append(f"name '{ev['name']['counterparty_doc']}' ≈ bank text ({ns*100:.0f}%)")
    lag = f"{abs(gap)}-day settlement lag" if gap is not None else None

    if status == "Matched":
        lead = (f"Matched to {best['line_id']} (confirmed by exact reference + amount)"
                if best.get("ref_confirmed") else f"Matched to {best['line_id']}")
        core = parts + ([lag] if lag else [])
        return f"{lead}: " + "; ".join(core) + f". Confidence {best['confidence']:.2f}."

    if status == "Flagged-ambiguous":
        b1, b2 = best, second
        return ("Two bank lines are both plausible — "
                f"{b1['line_id']} ({_fmt_bank(b1)}, conf {b1['confidence']:.2f}) and "
                f"{b2['line_id']} ({_fmt_bank(b2)}, conf {b2['confidence']:.2f}). "
                "Cannot determine a unique match; please confirm.")

    if status == "Flagged-window":
        return (f"{best['line_id']} matches on "
                + "; ".join(p for p in parts if "lag" not in p)
                + f", but it posted {ev['date']['bank']} — {abs(gap)} days after the "
                f"document date {ev['date']['doc']}, outside the ±{WINDOW_DAYS}-day "
                f"processing window. Confirm this is the same transaction.")

    # Flagged-review (generic, below auto-match threshold) — name the weakest factor
    notes = []
    if amt_ex.get("pct") is not None and not amt_ex.get("fx_explained") and amt_ex["pct"] > 0.005:
        notes.append(f"amount is {amt_ex['pct']*100:+.1f}% off ({amt_ex['bank']} vs doc "
                     f"{amt_ex['doc']})"
                     + ("" if amt_ex.get("fx_rate") else " with no FX rate on file"))
    if ns < 0.6:
        notes.append(f"weak name match ({ns*100:.0f}%)")
    if ev["reference"]["score"] is None:
        notes.append("no reference on the bank line to confirm")
    detail = "; ".join(notes) if notes else "several fields only partially agree"
    return (f"Best candidate {best['line_id']} ({_fmt_bank(best)}) scored "
            f"{best['confidence']:.2f}, below the {MATCH_TH:.2f} auto-match threshold: "
            f"{detail}. Needs review.")

# --------------------------------------------------------------------------- #
# reconcile one receipt
# --------------------------------------------------------------------------- #
def reconcile_one(receipt, stmt_df):
    flow, exp_dir, counterparty = infer_flow(receipt)
    r_date = _parse_date(receipt.get("transaction_date"))
    r_cur  = (receipt.get("currency") or "").upper()
    fx     = receipt.get("fx_rate")

    cands = []
    for _, bank in stmt_df.iterrows():
        bank = bank.to_dict()
        if bank["direction"] != exp_dir:                       # wrong money direction
            continue
        # currency must match, or be FX-explainable to HKD
        if not (bank["currency"] == r_cur or (fx and bank["currency"] == "HKD")):
            continue
        bd = _parse_date(bank["date"])
        if r_date and bd and abs((bd - r_date).days) > GATHER_DAYS:
            continue
        cands.append(score_pair(receipt, counterparty, bank))

    cands.sort(key=lambda c: c["confidence"], reverse=True)
    best   = cands[0] if cands else None
    second = cands[1] if len(cands) > 1 else None

    # ---- decision ----
    if best is None or best["confidence"] < REVIEW_TH:
        status, matched_id = "Unmatched", None
        reason = build_reason("Unmatched", None, None, receipt, counterparty)
    else:
        ambiguous = (second is not None and second["confidence"] >= AMBIG_2ND_TH
                     and (best["confidence"] - second["confidence"]) <= AMBIG_GAP)
        out_of_window = best["gap_days"] is not None and abs(best["gap_days"]) > WINDOW_DAYS
        if ambiguous:
            status, matched_id = "Flagged", best["line_id"]
            reason = build_reason("Flagged-ambiguous", best, second, receipt, counterparty)
        elif out_of_window:
            status, matched_id = "Flagged", best["line_id"]
            reason = build_reason("Flagged-window", best, second, receipt, counterparty)
        elif best["confidence"] >= MATCH_TH:
            status, matched_id = "Matched", best["line_id"]
            reason = build_reason("Matched", best, second, receipt, counterparty)
        else:
            status, matched_id = "Flagged", best["line_id"]
            reason = build_reason("Flagged-review", best, second, receipt, counterparty)

    return {
        "receipt_id": receipt.get("source_file"),
        "flow": flow,
        "counterparty": counterparty.get("name_normalized") or counterparty.get("name_original"),
        "status": status,
        "matched_bank_line_id": matched_id,
        "confidence_score": best["confidence"] if best else 0.0,
        "reason": reason,
        "subscores": best["subscores"] if best else {},
        "evidence": best["evidence"] if best else {},
        "candidates": cands[:3],   # for the UI detail view
    }

# --------------------------------------------------------------------------- #
# batch
# --------------------------------------------------------------------------- #
def reconcile_all(receipts_path=RECEIPTS):
    with open(receipts_path, encoding="utf-8") as f:
        receipts = json.load(f)
    stmt = load_statement()
    results = [reconcile_one(r, stmt) for r in receipts]

    # write JSON (rich) + CSV (flat)
    with open(os.path.join(ROOT, "reconciliation.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    import pandas as pd
    flat = [{
        "receipt_id": r["receipt_id"], "status": r["status"],
        "matched_bank_line_id": r["matched_bank_line_id"],
        "confidence_score": round(r["confidence_score"], 3),
        "flow": r["flow"], "counterparty": r["counterparty"],
        "reason": r["reason"],
    } for r in results]
    pd.DataFrame(flat).to_csv(os.path.join(ROOT, "reconciliation.csv"),
                              index=False, encoding="utf-8-sig")
    return results

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    results = reconcile_all()
    n = {"Matched": 0, "Flagged": 0, "Unmatched": 0}
    print(f"Reconciled {len(results)} receipts:\n")
    for r in results:
        n[r["status"]] += 1
        tag = {"Matched": "✓", "Flagged": "⚑", "Unmatched": "✗"}[r["status"]]
        mid = r["matched_bank_line_id"] or "—"
        print(f" {tag} {r['receipt_id']:14s} {r['status']:9s} {mid:7s} "
              f"conf={r['confidence_score']:.2f}")
        print(f"       {r['reason']}")
    print(f"\nSummary: {n['Matched']} Matched / {n['Flagged']} Flagged / "
          f"{n['Unmatched']} Unmatched")
    print("Wrote reconciliation.json + reconciliation.csv")

if __name__ == "__main__":
    main()
