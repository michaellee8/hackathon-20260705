# -*- coding: utf-8 -*-
"""
app.py  —  ReconcileAI  ·  Gainwise TT/LC parser + reconciliation
=================================================================
Emerald & Ether design system, Streamlit. Run:  streamlit run app.py

Pages:
  Dashboard        — bento stats + colour-coded reconciliation table.
  Document Review  — a receipt vs its matched bank line, with RED BOXES drawn on
                     the exact field(s) that failed, deterministic reason, and an
                     AI (gemini) cause hypothesis.
  TT ↔ LC Cross-check — compare a Telegraphic Transfer against its Letter of Credit;
                     mismatched fields are red-boxed on the document + AI narrative.
"""
from __future__ import annotations
import os, io, json, html, base64
import pandas as pd
import streamlit as st

import ai_gateway, annotate
from load_statement import load_statement

ROOT    = os.path.dirname(os.path.abspath(__file__))
DOC_PNG = os.path.join(ROOT, "data", "documents_png")
DOC_PDF = os.path.join(ROOT, "data", "documents")
ANN     = os.path.join(ROOT, "data", "annotated")
PAIRS   = os.path.join(ROOT, "data", "pairs")
TMP     = os.path.join(ROOT, "data", "_uploads")
os.makedirs(ANN, exist_ok=True); os.makedirs(TMP, exist_ok=True)

# ---- palette (from DESIGN.md: Emerald & Ether) ----
P   = "#006c49"; PC = "#10b981"; SEC = "#855300"; SECC = "#fea619"
TER = "#b91a24"; ERR = "#ba1a1a"; ONV = "#3c4a42"; INK = "#0b1c30"
OLV = "#bbcabf"; SURF_LOW = "#eff4ff"; INV = "#213145"
STATUS = {
    "Matched":   {"fg": "#0f7a4e", "bg": "#e3f4ea", "bar": PC,  "icon": "check_circle"},
    "Flagged":   {"fg": "#8a5a00", "bg": "#fdf2d6", "bar": SECC, "icon": "warning"},
    "Unmatched": {"fg": "#a3160f", "bg": "#fce8e6", "bar": TER, "icon": "error"},
}

st.set_page_config(page_title="ReconcileAI · Gainwise", page_icon="🏦", layout="wide")

# --------------------------------------------------------------------------- #
# CSS — Emerald & Ether
# --------------------------------------------------------------------------- #
st.markdown(f"""
<link href="https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@600;700;800&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@450;500&family=Material+Symbols+Outlined&display=swap" rel="stylesheet">
<style>
:root {{ --p:{P}; --pc:{PC}; --ter:{TER}; }}
html, body, [class*="css"], .stApp {{ font-family:'Inter',sans-serif; color:{INK}; }}
.stApp {{ background:#f8f9ff; }}
h1,h2,h3,h4 {{ font-family:'Hanken Grotesk',sans-serif !important; letter-spacing:-0.01em; }}
.block-container {{ padding-top:1.4rem; padding-bottom:2rem; max-width:1400px; }}
#MainMenu, footer, header[data-testid="stHeader"] {{ visibility:hidden; height:0; }}
[data-testid="stSidebar"] {{ background:#ffffff; border-right:1px solid {OLV}; }}
[data-testid="stSidebar"] .block-container {{ padding-top:1.2rem; }}
.material-symbols-outlined {{ font-size:20px; vertical-align:middle; }}
.mono {{ font-family:'JetBrains Mono',monospace; }}

/* brand */
.brand {{ display:flex; align-items:center; gap:10px; margin-bottom:6px; }}
.brand .logo {{ width:38px;height:38px;border-radius:10px;background:{PC};color:#00311e;
  display:flex;align-items:center;justify-content:center; }}
.brand h1 {{ font-size:22px; color:{P}; margin:0; font-weight:800; }}
.brand .sub {{ font-size:10px; letter-spacing:.16em; color:{ONV}; text-transform:uppercase; }}

/* stat bento */
.bento {{ display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin:6px 0 18px; }}
.stat {{ background:#fff; border:1px solid {OLV}; border-radius:16px; padding:18px 20px;
  box-shadow:0 4px 20px rgba(0,0,0,.04); }}
.stat .lab {{ display:flex; align-items:center; gap:8px; font-size:11px; font-weight:700;
  letter-spacing:.06em; text-transform:uppercase; color:{ONV}; margin-bottom:8px; }}
.stat .dot {{ width:11px;height:11px;border-radius:50%; }}
.stat .val {{ font-family:'Hanken Grotesk'; font-size:34px; font-weight:800; line-height:1; }}
.stat .note {{ font-size:12px; color:{ONV}; margin-left:6px; }}

/* chips */
.chip {{ padding:3px 11px; border-radius:999px; font-size:10px; font-weight:700;
  text-transform:uppercase; letter-spacing:.04em; white-space:nowrap; }}

/* reconciliation table */
table.recon {{ width:100%; border-collapse:collapse; background:#fff; border-radius:14px;
  overflow:hidden; border:1px solid {OLV}; box-shadow:0 4px 20px rgba(0,0,0,.04); }}
table.recon th {{ background:{SURF_LOW}; text-align:left; padding:12px 14px; font-size:11px;
  text-transform:uppercase; letter-spacing:.05em; color:{ONV}; font-weight:700;
  border-bottom:1px solid {OLV}; }}
table.recon td {{ padding:12px 14px; border-bottom:1px solid #eef1f6; font-size:13px;
  vertical-align:middle; }}
table.recon tr:last-child td {{ border-bottom:none; }}
.bar {{ width:96px; height:6px; background:#e3e9f2; border-radius:6px; display:inline-block;
  overflow:hidden; vertical-align:middle; margin-right:8px; }}
.bar > i {{ display:block; height:100%; border-radius:6px; }}
.reason {{ color:{ONV}; font-size:12px; max-width:520px; }}

/* generic card */
.card {{ background:#fff; border:1px solid {OLV}; border-radius:14px; padding:16px 18px;
  box-shadow:0 4px 20px rgba(0,0,0,.04); }}
.card h4 {{ margin:0 0 10px; font-size:15px; display:flex; align-items:center; gap:8px; }}
.kv {{ display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px dashed #eef1f6; font-size:13px; }}
.kv:last-child {{ border-bottom:none; }}
.kv .k {{ color:{ONV}; }}  .kv .v {{ font-weight:600; text-align:right; }}

/* sub-score bars */
.sub {{ margin:8px 0; }}
.sub .top {{ display:flex; justify-content:space-between; font-size:12px; margin-bottom:3px; }}
.sub .track {{ height:8px; background:#e3e9f2; border-radius:6px; overflow:hidden; }}
.sub .track > i {{ display:block; height:100%; background:{P}; border-radius:6px; }}

/* banners / boxes */
.banner {{ padding:12px 16px; border-radius:12px; font-weight:700; display:flex; gap:10px;
  align-items:center; font-size:15px; }}
.rbox {{ background:#fff8e1; border-left:4px solid {SECC}; padding:11px 14px; border-radius:6px;
  font-family:'JetBrains Mono',monospace; font-size:12px; white-space:pre-wrap; }}
.aibox {{ background:#eef7f1; border:1px solid #cfe8da; border-radius:12px; padding:12px 14px;
  display:flex; gap:12px; align-items:flex-start; }}
.aibox .av {{ width:30px;height:30px;border-radius:50%; background:{PC}; color:#00311e; flex:0 0 auto;
  display:flex;align-items:center;justify-content:center; font-weight:800; font-size:11px; }}
.legend {{ display:flex; gap:8px; align-items:flex-start; margin:5px 0; font-size:13px; }}
.legend .num {{ background:{TER}; color:#fff; width:20px;height:20px;border-radius:5px;
  display:flex;align-items:center;justify-content:center; font-weight:700; font-size:11px; flex:0 0 auto; }}
.docwrap {{ border:1px solid {OLV}; border-radius:12px; overflow:hidden; background:#fff; }}
.docwrap .hd {{ background:{SURF_LOW}; padding:8px 12px; font-size:12px; font-weight:700;
  border-bottom:1px solid {OLV}; display:flex; align-items:center; gap:6px; }}
</style>
""", unsafe_allow_html=True)

# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #
@st.cache_data
def _load():
    receipts = json.load(open(os.path.join(ROOT, "receipts.json"), encoding="utf-8"))
    reco     = json.load(open(os.path.join(ROOT, "reconciliation.json"), encoding="utf-8"))
    stmt     = load_statement()
    man = os.path.join(ROOT, "data", "ai_manifest.json")
    sug = os.path.join(ROOT, "data", "ai_suggestions.json")
    manifest = json.load(open(man, encoding="utf-8")) if os.path.exists(man) else {}
    suggest  = json.load(open(sug, encoding="utf-8")) if os.path.exists(sug) else {}
    pair_p = os.path.join(PAIRS, "pair_receipts.json")
    pairs = json.load(open(pair_p, encoding="utf-8")) if os.path.exists(pair_p) else {}
    return receipts, reco, stmt, manifest, suggest, pairs

receipts, reco, stmt, manifest, suggest, pairs = _load()
stmt_by_id = {r["line_id"]: r.to_dict() for _, r in stmt.iterrows()}
reco_by_id = {r["receipt_id"]: r for r in reco}
rec_by_id  = {r["source_file"]: r for r in receipts}

def money(cur, amt):
    if amt is None: return "—"
    return f"{cur} {amt:,.0f}" if cur == "JPY" else f"{cur} {amt:,.2f}"
def esc(x): return html.escape(str(x if x is not None else "—"))

# --------------------------------------------------------------------------- #
# sidebar
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.markdown(f"""<div class="brand"><div class="logo">
      <span class="material-symbols-outlined">account_balance</span></div>
      <div><h1>ReconcileAI</h1><div class="sub">Financial Integrity</div></div></div>""",
      unsafe_allow_html=True)
    page = st.radio("Navigate", ["📊  Dashboard", "🔍  Document Review", "🔗  TT ↔ LC Cross-check"],
                    label_visibility="collapsed")
    st.divider()
    gw = ai_gateway.gateway_available()
    st.markdown(f"**AI gateway:** {'🟢 connected' if gw else '⚪ offline'}  \n"
                f"`{ai_gateway.VISION_MODEL}`")
    st.caption("Extraction cites source text · reconciliation scores 4 explainable "
               "signals · red boxes flag the exact mismatched field on the page.")
    st.divider()
    st.markdown("**Scoring** — reference 0.35 · amount+FX 0.30 · name 0.20 · date 0.15  \n"
                "match ≥0.85 · review 0.50–0.85 · unmatched <0.50")

# --------------------------------------------------------------------------- #
# shared renderers
# --------------------------------------------------------------------------- #
def chip(status):
    s = STATUS[status]
    return f'<span class="chip" style="background:{s["bg"]};color:{s["fg"]}">{status}</span>'

def conf_bar_html(conf, status):
    s = STATUS[status]
    return (f'<span class="bar"><i style="width:{conf*100:.0f}%;background:{s["bar"]}"></i></span>'
            f'<span class="mono" style="font-size:12px">{conf:.2f}</span>')

def bank_card(bl):
    if not bl:
        return '<div class="card"><h4>🏦 Bank line</h4><div style="color:#8a5a00">No bank line matched.</div></div>'
    dirn = "credit (in)" if bl["direction"] == "CR" else "debit (out)"
    rows = [("Line id", bl["line_id"]), ("Value date", bl["date"]),
            ("Amount", money(bl["currency"], bl["amount"])), ("Direction", dirn),
            ("Bank reference", bl["reference_text"] or "—"), ("Details", bl["details_full"])]
    kv = "".join(f'<div class="kv"><span class="k">{esc(k)}</span>'
                 f'<span class="v mono">{esc(v)}</span></div>' for k, v in rows)
    return f'<div class="card"><h4>🏦 Matched bank line</h4>{kv}</div>'

def subscores_html(subs):
    label = {"reference": "Reference", "amount": "Amount", "name": "Name", "date": "Date"}
    out = ""
    for k, v in subs.items():
        out += (f'<div class="sub"><div class="top"><span>{label.get(k,k)}</span>'
                f'<span class="mono">{v:.2f}</span></div>'
                f'<div class="track"><i style="width:{min(max(v,0),1)*100:.0f}%"></i></div></div>')
    return f'<div class="card"><h4>📊 Confidence breakdown</h4>{out}</div>'

def ai_box(text):
    return (f'<div class="aibox"><div class="av">AI</div><div><b>{ai_gateway.VISION_MODEL} — '
            f'likely cause:</b><br>{esc(text)}</div></div>')

# =========================================================================== #
# PAGE: DASHBOARD
# =========================================================================== #
if page.endswith("Dashboard"):
    st.markdown("## Reconciliation Workspace")
    counts = {"Matched": 0, "Flagged": 0, "Unmatched": 0}
    for r in reco: counts[r["status"]] += 1
    auto = counts["Matched"] / max(len(reco), 1) * 100
    st.markdown(f"""<div class="bento">
      <div class="stat"><div class="lab"><span class="dot" style="background:{PC}"></span>Matched</div>
        <div class="val">{counts['Matched']}</div><span class="note">auto-cleared</span></div>
      <div class="stat"><div class="lab"><span class="dot" style="background:{SECC}"></span>Flagged</div>
        <div class="val">{counts['Flagged']}</div><span class="note">needs review</span></div>
      <div class="stat"><div class="lab"><span class="dot" style="background:{TER}"></span>Unmatched</div>
        <div class="val">{counts['Unmatched']}</div><span class="note">urgent</span></div>
      <div class="stat"><div class="lab"><span class="material-symbols-outlined" style="font-size:16px;color:{P}">bolt</span>Auto-clear rate</div>
        <div class="val">{auto:.0f}%</div><span class="note">of documents</span></div>
    </div>""", unsafe_allow_html=True)

    flt = st.radio("Filter", ["All records", "Flagged only", "Matched only", "Unmatched only"],
                   horizontal=True, label_visibility="collapsed")
    def keep(r):
        return (flt == "All records"
                or (flt == "Flagged only" and r["status"] == "Flagged")
                or (flt == "Matched only" and r["status"] == "Matched")
                or (flt == "Unmatched only" and r["status"] == "Unmatched"))

    rows_html = ""
    for r in reco:
        if not keep(r): continue
        s = STATUS[r["status"]]
        flow = r["flow"]
        flow_c = P if flow == "IN" else SEC
        rows_html += f"""<tr>
          <td><span class="dot" style="display:inline-block;width:11px;height:11px;border-radius:50%;background:{s['bar']}"></span></td>
          <td class="mono" style="color:{P}">{esc(r['receipt_id'])}</td>
          <td>{chip(r['status'])}</td>
          <td>{conf_bar_html(r['confidence_score'], r['status'])}</td>
          <td class="mono">{esc(r['matched_bank_line_id'] or '—')}</td>
          <td style="font-weight:700;color:{flow_c}">{esc(flow)}</td>
          <td style="font-weight:600">{esc(r['counterparty'])}</td>
          <td class="reason">{esc(r['reason'])}</td></tr>"""
    st.markdown(f"""<table class="recon"><thead><tr>
      <th style="width:34px"></th><th>Receipt</th><th>Status</th><th>Confidence</th>
      <th>Bank line</th><th>Flow</th><th>Counterparty</th><th>Reason</th></tr></thead>
      <tbody>{rows_html}</tbody></table>""", unsafe_allow_html=True)
    st.caption(f"Showing {sum(keep(r) for r in reco)} of {len(reco)} documents · "
               "green = auto-cleared, amber = review, red = unmatched.")

# =========================================================================== #
# PAGE: DOCUMENT REVIEW
# =========================================================================== #
elif page.endswith("Document Review"):
    st.markdown("## Document Review")
    ids = [r["receipt_id"] for r in reco]
    # default to a flagged one so the red boxes show immediately
    default = next((i for i in ids if reco_by_id[i]["status"] != "Matched"), ids[0])
    pick = st.selectbox("Document", ids, index=ids.index(default))
    r  = reco_by_id[pick]
    rc = rec_by_id[pick]
    s  = STATUS[r["status"]]

    st.markdown(f'<div class="banner" style="background:{s["bg"]};color:{s["fg"]}">'
                f'<span class="material-symbols-outlined">{s["icon"]}</span>'
                f'{r["status"]} · confidence {r["confidence_score"]:.2f} · {esc(r["counterparty"])}'
                f'</div>', unsafe_allow_html=True)
    st.write("")

    left, right = st.columns([1, 1], gap="large")
    with left:
        man = manifest.get(pick, {})
        ann_path = os.path.join(ROOT, man["annotated"]) if man.get("annotated") else None
        img = ann_path if (ann_path and os.path.exists(ann_path)) else \
              os.path.join(DOC_PNG, pick.replace(".pdf", ".png"))
        hd = "🔴 Document — mismatch flagged" if man.get("boxes") else "📄 Document"
        st.markdown(f'<div class="docwrap"><div class="hd">{hd}</div></div>', unsafe_allow_html=True)
        st.image(img, use_container_width=True)
        for i, b in enumerate(man.get("boxes", []), 1):
            st.markdown(f'<div class="legend"><span class="num">{i}</span>'
                        f'<span><b>{esc(b["field"])}</b> — {esc(b["note"])}</span></div>',
                        unsafe_allow_html=True)
    with right:
        st.markdown(bank_card(stmt_by_id.get(r["matched_bank_line_id"])), unsafe_allow_html=True)
        st.write("")
        st.markdown(subscores_html(r.get("subscores", {})), unsafe_allow_html=True)

    st.write("")
    st.markdown(f'<div class="card"><h4>🧾 System reason (audit-grade, from the compared values)</h4>'
                f'<div style="font-size:13px">{esc(r["reason"])}</div></div>', unsafe_allow_html=True)
    ai_txt = suggest.get(pick)
    if ai_txt:
        st.write("")
        st.markdown(ai_box(ai_txt), unsafe_allow_html=True)
    elif r["status"] != "Matched" and ai_gateway.gateway_available():
        if st.button("💡 Ask the AI gateway for the likely cause"):
            with st.spinner("Analysing…"):
                t = ai_gateway.explain_discrepancy(rc, r)
            if t: st.markdown(ai_box(t), unsafe_allow_html=True)

# =========================================================================== #
# PAGE: TT ↔ LC CROSS-CHECK
# =========================================================================== #
else:
    st.markdown("## TT ↔ LC Cross-check")
    st.caption("Compare a Telegraphic Transfer against its Letter of Credit. Fields that "
               "disagree are boxed in red on the document, with an AI risk note.")

    # option to upload, else use the built-in mismatching pair or any two sample docs
    all_docs = {**pairs, **{f: rec_by_id[f] for f in rec_by_id}}
    src = st.radio("Source", ["Built-in TT↔LC pair (planted mismatch)",
                              "Pick two sample documents", "Upload two PDFs"], horizontal=False)

    doc_a = doc_b = png_a = png_b = None
    if src.startswith("Built-in"):
        doc_a, doc_b = pairs.get("tt_pair.pdf"), pairs.get("lc_pair.pdf")
        png_a = os.path.join(PAIRS, "tt_pair.png"); png_b = os.path.join(PAIRS, "lc_pair.png")
    elif src.startswith("Pick"):
        c1, c2 = st.columns(2)
        keys = list(all_docs.keys())
        a = c1.selectbox("Document A (TT)", keys, index=keys.index("tt_pair.pdf") if "tt_pair.pdf" in keys else 0)
        b = c2.selectbox("Document B (LC)", keys, index=keys.index("lc_pair.pdf") if "lc_pair.pdf" in keys else 0)
        doc_a, doc_b = all_docs[a], all_docs[b]
        png_a = os.path.join(PAIRS if a.startswith(("tt_pair","lc_pair")) else DOC_PNG, a.replace(".pdf",".png"))
        png_b = os.path.join(PAIRS if b.startswith(("tt_pair","lc_pair")) else DOC_PNG, b.replace(".pdf",".png"))
    else:
        if not ai_gateway.gateway_available():
            st.warning("Uploading your own PDFs needs the AI gateway (set in .env) for vision extraction.")
        c1, c2 = st.columns(2)
        fa = c1.file_uploader("Document A (TT)", type=["pdf", "png", "jpg"], key="ua")
        fb = c2.file_uploader("Document B (LC)", type=["pdf", "png", "jpg"], key="ub")
        if fa and fb and ai_gateway.gateway_available():
            import fitz
            def _to_png(f, tag):
                p = os.path.join(TMP, tag + "_" + f.name)
                open(p, "wb").write(f.getbuffer())
                if p.lower().endswith(".pdf"):
                    d = fitz.open(p); pix = d[0].get_pixmap(dpi=150)
                    png = p + ".png"; pix.save(png); d.close(); return png
                return p
            with st.spinner("Extracting both documents via the AI gateway…"):
                png_a, png_b = _to_png(fa, "a"), _to_png(fb, "b")
                doc_a, doc_b = ai_gateway.extract_fields(png_a), ai_gateway.extract_fields(png_b)

    if doc_a and doc_b:
        res = ai_gateway.compare_documents(doc_a, doc_b)
        mism = set(res["mismatched_fields"])
        n_ok = sum(c["match"] for c in res["checks"])
        badge = (STATUS["Matched"] if not mism else STATUS["Flagged"])
        st.markdown(f'<div class="banner" style="background:{badge["bg"]};color:{badge["fg"]}">'
                    f'<span class="material-symbols-outlined">{badge["icon"]}</span>'
                    f'{n_ok}/{len(res["checks"])} fields agree · '
                    f'{"no discrepancies" if not mism else str(len(mism))+" discrepancy field(s): "+", ".join(sorted(mism))}'
                    f'</div>', unsafe_allow_html=True)
        st.write("")

        left, right = st.columns([1, 1], gap="large")
        with left:
            # red-box the mismatched fields on document A
            img = png_a
            if mism and png_a and os.path.exists(png_a) and ai_gateway.gateway_available():
                boxes = ai_gateway.locate_fields(png_a)
                draw = [{"bbox": boxes.get(f), "note": f"disagrees with the LC"} for f in mism if boxes.get(f)]
                if draw:
                    out = os.path.join(TMP, "xcheck_A.png")
                    annotate.draw_boxes(png_a, draw, out); img = out
            st.markdown('<div class="docwrap"><div class="hd">🔴 Document A (TT) — mismatches boxed</div></div>',
                        unsafe_allow_html=True)
            if img and os.path.exists(img): st.image(img, use_container_width=True)
        with right:
            rows = ""
            for c in res["checks"]:
                ok = c["match"]
                col = STATUS["Matched"] if ok else STATUS["Flagged"]
                ic  = "check_circle" if ok else "cancel"
                rows += (f'<div class="kv"><span class="k">{esc(c["field"])}</span>'
                         f'<span class="v"><span class="material-symbols-outlined" '
                         f'style="font-size:16px;color:{col["fg"]}">{ic}</span></span></div>'
                         f'<div style="font-size:12px;color:{ONV};margin:-2px 0 6px">'
                         f'TT: <span class="mono">{esc(c["a"])}</span> · '
                         f'LC: <span class="mono">{esc(c["b"])}</span>'
                         f'{" · "+esc(c["note"]) if c["note"] else ""}</div>')
            st.markdown(f'<div class="card"><h4>🔎 Field-by-field cross-check</h4>{rows}</div>',
                        unsafe_allow_html=True)
        if res.get("narrative"):
            st.write("")
            st.markdown(ai_box(res["narrative"]), unsafe_allow_html=True)
    elif src.startswith("Upload"):
        st.info("Upload a TT and its LC (PDF or image) to cross-check them.")
