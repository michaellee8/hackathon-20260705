# -*- coding: utf-8 -*-
"""
prepare_ai.py  —  precompute the AI layer so the demo is instant + offline-repeatable
=====================================================================================
For every reconciliation result:
  * locate the key fields on the page (vision → data/field_boxes.json)
  * for flagged/unmatched docs, render a red-boxed image of the offending field(s)
    → data/annotated/<receipt>.png
  * get a plain-English "why" from the gateway → data/ai_suggestions.json

Run after match.py. Safe to re-run (everything caches). Degrades gracefully if the
gateway is unavailable — you just get no boxes/suggestions, never a crash.
"""
from __future__ import annotations
import os, sys, json
import ai_gateway, annotate

ROOT = os.path.dirname(os.path.abspath(__file__))
PNG  = os.path.join(ROOT, "data", "documents_png")
ANN  = os.path.join(ROOT, "data", "annotated")

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    reco = json.load(open(os.path.join(ROOT, "reconciliation.json"), encoding="utf-8"))
    receipts = {r["source_file"]: r for r in
                json.load(open(os.path.join(ROOT, "receipts.json"), encoding="utf-8"))}
    os.makedirs(ANN, exist_ok=True)

    if not ai_gateway.gateway_available():
        print("Gateway not configured (.env). Skipping AI precompute — the app will "
              "run on the deterministic pipeline only.")
        return

    manifest = {}
    for r in reco:
        rid = r["receipt_id"]
        png = os.path.join(PNG, rid.replace(".pdf", ".png"))
        if not os.path.exists(png):
            continue
        boxes = ai_gateway.locate_fields(png)        # cached vision call
        entry = {"located": bool(boxes)}
        if r["status"] != "Matched":
            fields = ai_gateway.mismatch_fields(r)
            draw = [{"bbox": boxes.get(f), "note": note} for f, note in fields if boxes.get(f)]
            if draw:
                out = os.path.join(ANN, rid.replace(".pdf", ".png"))
                annotate.draw_boxes(png, draw, out)
                entry["annotated"] = os.path.relpath(out, ROOT)
                entry["boxes"] = [{"field": f, "note": n} for f, n in fields if boxes.get(f)]
            sug = ai_gateway.explain_discrepancy(receipts.get(rid, {}), r)
            if sug:
                entry["ai_suggestion"] = sug
        manifest[rid] = entry
        tag = {"Matched": "✓", "Flagged": "⚑", "Unmatched": "✗"}[r["status"]]
        boxed = len(entry.get("boxes", []))
        print(f" {tag} {rid:14s} {r['status']:9s} boxes={boxed} "
              f"{'· AI note' if entry.get('ai_suggestion') else ''}")

    json.dump(manifest, open(os.path.join(ROOT, "data", "ai_manifest.json"), "w",
              encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\nWrote data/ai_manifest.json ({len(manifest)} docs), "
          f"annotated images in data/annotated/, model={ai_gateway.VISION_MODEL}")

if __name__ == "__main__":
    main()
