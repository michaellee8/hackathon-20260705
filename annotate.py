# -*- coding: utf-8 -*-
"""
annotate.py  —  draw red discrepancy boxes on a document image
==============================================================
Given a document PNG and a list of {bbox (0-1000 normalized), label, note},
render red rectangles + captions at the exact field locations, so a reviewer
sees WHICH part of the document failed and WHY. Boxes come from the vision model
(ai_gateway.locate_fields); notes come from reconciliation.
"""
from __future__ import annotations
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
RED  = (220, 38, 38)          # tertiary / error red
RED_FILL = (220, 38, 38, 38)  # translucent wash

def _font(size):
    for p in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def draw_boxes(png_path: str, boxes: list, out_path: str) -> str:
    """boxes: list of dicts {bbox:[x0,y0,x1,y1] in 0-1000, note:str}. Returns out_path."""
    base = Image.open(png_path).convert("RGBA")
    W, H = base.size
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    f = _font(max(15, W // 55))

    for i, b in enumerate(boxes, 1):
        bb = b.get("bbox")
        if not bb or len(bb) != 4:
            continue
        # Gemini native box format: [ymin, xmin, ymax, xmax], 0-1000 normalized
        ymin, xmin, ymax, xmax = [c / 1000.0 for c in bb]
        px0, px1 = sorted((xmin * W, xmax * W))
        py0, py1 = sorted((ymin * H, ymax * H))
        pad = 6
        px0, py0, px1, py1 = px0 - pad, py0 - pad, px1 + pad, py1 + pad
        d.rectangle([px0, py0, px1, py1], fill=RED_FILL)
        for w in range(3):        # a 3px ring
            d.rectangle([px0 - w, py0 - w, px1 + w, py1 + w], outline=RED, width=1)
        # numbered tag at the top-left corner of the box
        tag = str(i)
        tw = d.textlength(tag, font=f)
        d.rectangle([px0, py0 - (f.size + 8), px0 + tw + 12, py0], fill=RED)
        d.text((px0 + 6, py0 - (f.size + 6)), tag, fill="white", font=f)

    out = Image.alpha_composite(base, overlay).convert("RGB")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    out.save(out_path, "PNG")
    return out_path

if __name__ == "__main__":
    # quick self-test: box the amount on tt_0004 using the vision model
    import ai_gateway
    png = os.path.join(ROOT, "data", "documents_png", "tt_0004.png")
    boxes = ai_gateway.locate_fields(png, force=True)
    print("located:", boxes)
    b = boxes.get("amount")
    out = os.path.join(ROOT, "data", "annotated", "tt_0004_test.png")
    if b:
        draw_boxes(png, [{"bbox": b, "note": "amount"}], out)
        print("wrote", out)
