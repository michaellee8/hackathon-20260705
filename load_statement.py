# -*- coding: utf-8 -*-
"""
load_statement.py  —  normalize the bank statement
===================================================
Maps the real bank statement's actual columns to the shape reconciliation needs:

    line_id, date, amount, direction, currency, counterparty_text, reference_text, raw

The sample statement (data/bank_statement.xlsx / .csv) is deliberately messy —
separate Debit/Credit columns, counterparty buried in a free-text
"Transaction Details" field, Chinese descriptions on CNY lines. This module is
where that real-world shape gets turned into something matchable. If the actual
Gainwise statement has different columns, this is the ONE place to remap.
"""
from __future__ import annotations
import os, re
import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_XLSX = os.path.join(ROOT, "data", "bank_statement.xlsx")
DEFAULT_CSV  = os.path.join(ROOT, "data", "bank_statement.csv")

# How the real statement's columns map onto our normalized fields.
COLMAP = {
    "date":             "Value Date",
    "counterparty_ref": "Bank Ref",
    "details":          "Transaction Details",
    "debit":            "Debit",
    "credit":           "Credit",
    "currency":         "Ccy",
}

def _num(x):
    if x is None:
        return None
    s = str(x).strip().replace(",", "")
    if s == "" or s.lower() == "nan":
        return None
    try:
        return float(s)
    except ValueError:
        return None

def load_statement(path: str | None = None) -> pd.DataFrame:
    """Return a normalized DataFrame. Accepts .xlsx or .csv."""
    if path is None:
        path = DEFAULT_XLSX if os.path.exists(DEFAULT_XLSX) else DEFAULT_CSV
    if path.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(path, dtype=str)
    else:
        df = pd.read_csv(path, dtype=str)
    df = df.fillna("")

    rows = []
    for i, r in df.iterrows():
        debit  = _num(r.get(COLMAP["debit"], ""))
        credit = _num(r.get(COLMAP["credit"], ""))
        if credit is not None:
            amount, direction = credit, "CR"     # money IN  (Gainwise received)
        elif debit is not None:
            amount, direction = debit, "DR"      # money OUT (Gainwise paid)
        else:
            amount, direction = None, "?"
        details = str(r.get(COLMAP["details"], "")).strip()
        rows.append({
            "line_id":          f"BL{i + 1:04d}",
            "date":             str(r.get(COLMAP["date"], "")).strip(),
            "amount":           amount,
            "direction":        direction,
            "currency":         str(r.get(COLMAP["currency"], "")).strip().upper(),
            "counterparty_text": _counterparty(details),
            "reference_text":   str(r.get(COLMAP["counterparty_ref"], "")).strip(),
            "details_full":     details,
        })
    return pd.DataFrame(rows)

# Leading transaction-type keywords to peel off so the counterparty name is what's
# left for fuzzy matching. Kept small and explicit — not a black box.
_NOISE = [
    "OUTWARD TT", "INWARD TT", "OUTWARD REMITTANCE", "INWARD CREDIT", "INWARD FPS PAYMENT",
    "DOC CREDIT PROCEEDS", "IMPORT LC SETTLEMENT", "TT PYMT", "TT ", "AUTOPAY",
    "境外汇入汇款", "境外汇入", "电汇汇出", "电汇", "汇出",
]
def _counterparty(details: str) -> str:
    """Best-effort counterparty substring from the free-text details (kept for display
    and fuzzy matching; the full string is preserved in details_full)."""
    s = details
    for kw in _NOISE:
        if s.upper().startswith(kw.upper()):
            s = s[len(kw):]
            break
        if s.startswith(kw):
            s = s[len(kw):]
            break
    return s.strip(" :-")

if __name__ == "__main__":
    import sys
    df = load_statement()
    with pd.option_context("display.max_columns", None, "display.width", 200):
        sys.stdout.reconfigure(encoding="utf-8")
        print(df.to_string(index=False))
    print(f"\n{len(df)} lines loaded from the statement.")
