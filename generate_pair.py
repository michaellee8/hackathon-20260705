# -*- coding: utf-8 -*-
"""
generate_pair.py  —  a matched TT<->LC pair with planted discrepancies
======================================================================
For the "cross-check a TT against its LC" demo. Produces two documents that
reference the SAME letter of credit but disagree on two fields:

  * amount     — the TT pays USD 108,000 against an LC opened for USD 120,000
  * beneficiary — the TT names "…Trading Co." where the LC names "…Lighting Co."

Written to data/pairs/ (kept OUT of the bank-reconciliation set so it doesn't
disturb the 6/3/1 result). Also emits data/pairs/pair_receipts.json with the
pre-extracted fields so the app can cross-check + red-box without a live call.
"""
from __future__ import annotations
import os, json, fitz
import generate_data as gd

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT  = os.path.join(ROOT, "data", "pairs")
os.makedirs(OUT, exist_ok=True)

HSBC = ("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行")

LC = dict(
    file="lc_pair", type="LC", lang="en", direction="OUT", letterhead=HSBC,
    reference="LC-HSBC-90021", date="2026-06-10",
    amount=120_000.0, currency="USD", fx_rate=None, amount_local=None,
    remitter_o=gd.GAINWISE_EN, remitter_n="Gainwise Trading HK",
    beneficiary_o="Zhongshan Brightway Lighting Co., Ltd.",
    beneficiary_n="Zhongshan Brightway Lighting",
    remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
    beneficiary_bank="Bank of China, Zhongshan (中国银行中山分行)",
    purpose="Documentary credit — LED lighting fixtures (PO GW-4600)",
)
TT = dict(
    file="tt_pair", type="TT", lang="en", direction="OUT", letterhead=HSBC,
    reference="LC-HSBC-90021", date="2026-06-13",
    amount=108_000.0, currency="USD", fx_rate=None, amount_local=None,   # 12,000 short
    remitter_o=gd.GAINWISE_EN, remitter_n="Gainwise Trading HK",
    beneficiary_o="Zhongshan Brightway Trading Co., Ltd.",               # Trading != Lighting
    beneficiary_n="Zhongshan Brightway Trading",
    remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
    beneficiary_bank="Bank of China, Zhongshan (中国银行中山分行)",
    purpose="Payment against LC-HSBC-90021 (PO GW-4600)",
)

def _receipt(d):
    return {
        "source_file": d["file"] + ".pdf", "document_type": d["type"],
        "reference_number": d["reference"], "transaction_date": d["date"],
        "amount": d["amount"], "currency": d["currency"], "fx_rate": d["fx_rate"],
        "amount_local": d["amount_local"],
        "remitter": {"name_original": d["remitter_o"], "name_normalized": d["remitter_n"]},
        "beneficiary": {"name_original": d["beneficiary_o"], "name_normalized": d["beneficiary_n"]},
        "remitting_bank": d["remitting_bank"], "beneficiary_bank": d["beneficiary_bank"],
        "purpose_narrative": d["purpose"], "extraction_confidence": "high",
        "raw_excerpt": f"AMOUNT: {gd.money(d['amount'], d['currency'])}\n"
                       f"BENEFICIARY: {d['beneficiary_o']}\nLC/REF: {d['reference']}\n"
                       f"VALUE DATE: {d['date']}",
        "extraction_engine": "offline-demo-stub",
    }

def main():
    receipts = {}
    for d in (LC, TT):
        img = gd.render_doc(d)
        png = os.path.join(OUT, d["file"] + ".png")
        pdf = os.path.join(OUT, d["file"] + ".pdf")
        img.save(png, "PNG")
        doc = fitz.open(); page = doc.new_page(width=595, height=842)
        page.insert_image(fitz.Rect(0, 0, 595, 842), filename=png)
        doc.save(pdf); doc.close()
        receipts[d["file"] + ".pdf"] = _receipt(d)
        print(f"  {d['file']:9s} {d['type']}  {gd.money(d['amount'], d['currency'])}  "
              f"benef={d['beneficiary_n']}")
    json.dump(receipts, open(os.path.join(OUT, "pair_receipts.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"\nWrote pair to {OUT} (lc_pair vs tt_pair). Planted mismatches: amount, beneficiary.")

if __name__ == "__main__":
    main()
