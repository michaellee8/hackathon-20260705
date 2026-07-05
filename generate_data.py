# -*- coding: utf-8 -*-
"""
generate_data.py  —  Gainwise TT/LC reconciliation hackathon
=============================================================
Generates a REALISTIC (non-toy) international-trade dataset for the
"TT/LC parser + reconciliation" track:

  data/documents/*.pdf        scanned-looking Telegraphic Transfer (TT) &
                              Letter of Credit (LC) advices, in EN / 中文 / 日本語
  data/documents_png/*.png    same pages as PNG (handy for the Streamlit preview)
  data/bank_statement.xlsx    a multi-currency HK bank statement (messy real-ish shape)
  data/bank_statement.csv     same, as CSV
  data/ground_truth.json      answer key (NEVER fed to the extractor) — expected
                              fields + expected reconciliation outcome per document,
                              so we can score extraction + matching honestly.

Design goals
------------
* Multilingual: Chinese (simplified + traditional) + Japanese + English.
* Both money-flow directions:
    - OUT: Gainwise pays JP/CN suppliers            -> bank DEBIT
    - IN : HK/CN customers pay Gainwise              -> bank CREDIT
* Deliberately tricky reconciliation cases baked in (FX gap, bank-charge gap,
  ambiguous double match, out-of-window date, genuinely unmatched).
* Bank statement columns do NOT line up with our normalized schema on purpose,
  so the load_statement.py mapping step has real work to do.

Run:  python generate_data.py
"""
from __future__ import annotations
import os, json, random, datetime as dt
from PIL import Image, ImageDraw, ImageFont
import fitz  # PyMuPDF

try:
    import numpy as np
    HAVE_NUMPY = True
except Exception:
    HAVE_NUMPY = False

random.seed(42)

ROOT      = os.path.dirname(os.path.abspath(__file__))
DATA      = os.path.join(ROOT, "data")
DOC_PDF   = os.path.join(DATA, "documents")
DOC_PNG   = os.path.join(DATA, "documents_png")
for d in (DATA, DOC_PDF, DOC_PNG):
    os.makedirs(d, exist_ok=True)

# --------------------------------------------------------------------------- #
# Fonts (Windows system fonts confirmed present on this box)
# --------------------------------------------------------------------------- #
FONT_FILES = {
    "lat":  (r"C:\Windows\Fonts\arial.ttf",   0),   # Latin regular
    "latb": (r"C:\Windows\Fonts\arialbd.ttf",  0),  # Latin bold
    "mono": (r"C:\Windows\Fonts\cour.ttf",     0),  # monospace (refs / numbers)
    "zh":   (r"C:\Windows\Fonts\msyh.ttc",     0),  # Microsoft YaHei (中文 简/繁 + Latin)
    "zhb":  (r"C:\Windows\Fonts\msyhbd.ttc",   0),  # YaHei Bold
    "ja":   (r"C:\Windows\Fonts\YuGothM.ttc",  0),  # Yu Gothic Medium (日本語)
}
_FCACHE: dict = {}
def F(kind: str, size: int) -> ImageFont.FreeTypeFont:
    key = (kind, size)
    if key not in _FCACHE:
        path, idx = FONT_FILES[kind]
        _FCACHE[key] = ImageFont.truetype(path, size, index=idx)
    return _FCACHE[key]

# Which value-font to use given a document's primary language
def val_font(lang: str) -> str:
    return {"en": "lat", "zh": "zh", "ja": "ja"}[lang]
def val_font_b(lang: str) -> str:
    return {"en": "latb", "zh": "zhb", "ja": "ja"}[lang]

INK   = (28, 30, 36)
GREY  = (90, 94, 104)
LINE  = (150, 154, 164)
PAPER = (247, 246, 242)
BANKC = (12, 60, 120)     # bank navy
STAMP = (176, 42, 46)     # chop red

# --------------------------------------------------------------------------- #
# Ground-truth transaction spec  (this IS the source of truth)
# --------------------------------------------------------------------------- #
# Each doc: file, type, lang, direction, letterhead bank, all extractable fields,
# expected reconciliation outcome, and the bank line(s) it should reconcile to.
GAINWISE_EN = "Gainwise Trading (HK) Limited"
GAINWISE_TC = "昇威貿易(香港)有限公司"
GAINWISE_SC = "昇威贸易(香港)有限公司"
GAINWISE_ADDR = "Unit 1208, Kwai Chung Industrial Centre, N.T., Hong Kong"

DOCS = [
    # 1 — TT, Japanese supplier, OUT, JPY, clean (tests JP + name-normalize + 2d lag)
    dict(
        file="tt_0001", type="TT", lang="ja", direction="OUT",
        letterhead=("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行"),
        reference="TTJP-2606-0091", date="2026-06-10",
        amount=5_200_000.0, currency="JPY", fx_rate=None, amount_local=None,
        remitter_o=GAINWISE_EN, remitter_n="Gainwise Trading HK",
        beneficiary_o="山田精密工業株式会社", beneficiary_n="Yamada Precision Industry",
        remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
        beneficiary_bank="MUFG Bank, Ltd. / 三菱UFJ銀行",
        purpose="機械部品代金 / Payment for machine parts (PO GW-4471)",
        expected=dict(status="Matched", trick=None),
        bank_lines=[dict(role="match", date="2026-06-12", dr_cr="DR",
                         amount=5_200_000.0, currency="JPY",
                         desc="OUTWARD TT  YAMADA PRECISION IND CO LTD  PO GW4471",
                         ref="TTJP26060091")],
    ),
    # 2 — TT, Shenzhen supplier, OUT, CNY, simplified Chinese, clean (strong ref)
    dict(
        file="tt_0002", type="TT", lang="zh", direction="OUT",
        letterhead=("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行"),
        reference="DH20260615", date="2026-06-15",
        amount=680_000.0, currency="CNY", fx_rate=None, amount_local=None,
        remitter_o=GAINWISE_SC, remitter_n="Gainwise Trading HK",
        beneficiary_o="深圳市华强电子有限公司", beneficiary_n="Shenzhen Huaqiang Electronics",
        remitting_bank="香港上海滙豐銀行 (HSBC Hong Kong)",
        beneficiary_bank="中国工商银行深圳分行 (ICBC Shenzhen)",
        purpose="货款/电子元件采购 合同号 HT-2026-0342",
        expected=dict(status="Matched", trick=None),
        bank_lines=[dict(role="match", date="2026-06-16", dr_cr="DR",
                         amount=680_000.0, currency="CNY",
                         desc="电汇汇出 深圳市华强电子有限公司 货款 HT20260342",
                         ref="DH20260615")],
    ),
    # 3 — TT, Dongguan supplier, OUT, USD doc settled in HKD (FX-explained match)
    dict(
        file="tt_0003", type="TT", lang="en", direction="OUT",
        letterhead=("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行"),
        reference="TTHK-2606-3320", date="2026-06-17",
        amount=42_000.0, currency="USD", fx_rate=7.80, amount_local=327_600.0,
        remitter_o=GAINWISE_EN, remitter_n="Gainwise Trading HK",
        beneficiary_o="東莞市精密五金製造有限公司", beneficiary_n="Dongguan Precision Hardware Manufacturing",
        remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
        beneficiary_bank="China Construction Bank, Dongguan (中国建设银行东莞分行)",
        purpose="Payment for hardware components / 五金配件货款 (PO GW-4489)",
        expected=dict(status="Matched", trick="FX: USD document settled as HKD at 7.80"),
        bank_lines=[dict(role="match", date="2026-06-17", dr_cr="DR",
                         amount=327_600.0, currency="HKD",
                         desc="TT PYMT  DONGGUAN PRECISION HW MFG  FX@7.80  PO GW4489",
                         ref="TTHK26063320")],
    ),
    # 4 — TT, OUT, TRICKY: amount 3.1% off, same currency, NO fx on file (bank charge)
    dict(
        file="tt_0004", type="TT", lang="en", direction="OUT",
        letterhead=("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行"),
        reference="TTHK-2606-3357", date="2026-06-20",
        amount=30_000.0, currency="USD", fx_rate=None, amount_local=None,
        remitter_o=GAINWISE_EN, remitter_n="Gainwise Trading HK",
        beneficiary_o="广州市浩宇塑胶制品有限公司", beneficiary_n="Guangzhou Haoyu Plastics",
        remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
        beneficiary_bank="China Merchants Bank, Guangzhou (招商银行广州分行)",
        purpose="Payment for plastic moulded parts (PO GW-4501)",
        expected=dict(status="Flagged", trick="amount 3.1% higher than doc, no FX rate on file"),
        bank_lines=[dict(role="match", date="2026-06-21", dr_cr="DR",
                         amount=30_930.0, currency="USD",
                         desc="OUTWARD REMITTANCE  GUANGZHOU HAOYU PLASTIC PRODUCTS",
                         ref="")],   # no bank ref -> ref score can't rescue it
    ),
    # 5 — LC, export, IN, USD, customer pays Gainwise (fuzzy name + 6d lag)
    dict(
        file="lc_0005", type="LC", lang="en", direction="IN",
        letterhead=("Standard Chartered Bank (Hong Kong) Limited", "渣打銀行(香港)"),
        reference="LC-SCB-8823166", date="2026-06-05",
        amount=120_000.0, currency="USD", fx_rate=None, amount_local=None,
        remitter_o="Li & Fung (Trading) Limited", remitter_n="Li Fung Trading",
        beneficiary_o=GAINWISE_EN, beneficiary_n="Gainwise Trading HK",
        remitting_bank="Standard Chartered Bank (Hong Kong) Limited",
        beneficiary_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
        purpose="Documentary credit settlement — export of consumer goods (INV-GW-2026-0771)",
        expected=dict(status="Matched", trick="LC + fuzzy name (Li & Fung Trdg) + 6-day lag"),
        bank_lines=[dict(role="match", date="2026-06-11", dr_cr="CR",
                         amount=120_000.0, currency="USD",
                         desc="DOC CREDIT PROCEEDS  LI & FUNG TRDG LTD  INV GW20260771",
                         ref="LC8823166")],
    ),
    # 6 — TT, IN, Guangzhou customer pays Gainwise, CNY, simplified Chinese, clean
    dict(
        file="tt_0006", type="TT", lang="zh", direction="IN",
        letterhead=("Bank of China (Hong Kong) Limited", "中國銀行(香港)"),
        reference="GZ20260618", date="2026-06-18",
        amount=355_000.0, currency="CNY", fx_rate=None, amount_local=None,
        remitter_o="广州盛世商贸有限公司", remitter_n="Guangzhou Shengshi Trading",
        beneficiary_o=GAINWISE_SC, beneficiary_n="Gainwise Trading HK",
        remitting_bank="中国工商银行广州分行 (ICBC Guangzhou)",
        beneficiary_bank="中國銀行(香港) (Bank of China Hong Kong)",
        purpose="货款汇入 订单号 SO-2026-0208",
        expected=dict(status="Matched", trick=None),
        bank_lines=[dict(role="match", date="2026-06-19", dr_cr="CR",
                         amount=355_000.0, currency="CNY",
                         desc="境外汇入汇款 广州盛世商贸有限公司 货款 SO20260208",
                         ref="GZ20260618")],
    ),
    # 7 — TT, IN, TRICKY: two plausible bank lines, no ref to disambiguate
    dict(
        file="tt_0007", type="TT", lang="zh", direction="IN",
        letterhead=("Hang Seng Bank Limited", "恒生銀行"),
        reference="TTHK-2606-4410", date="2026-06-22",
        amount=88_000.0, currency="HKD", fx_rate=None, amount_local=None,
        remitter_o="建興電子(香港)有限公司", remitter_n="Kin Hing Electronics HK",
        beneficiary_o=GAINWISE_TC, beneficiary_n="Gainwise Trading HK",
        remitting_bank="恒生銀行 (Hang Seng Bank)",
        beneficiary_bank="香港上海滙豐銀行 (HSBC Hong Kong)",
        purpose="貨款 / Payment for order SO-2026-0215",
        expected=dict(status="Flagged", trick="two HKD 88,000 credits within window, similar names"),
        bank_lines=[
            dict(role="match", date="2026-06-22", dr_cr="CR", amount=88_000.0, currency="HKD",
                 desc="INWARD CREDIT  KIN HING ELECTRONICS (HK) LTD", ref=""),
            dict(role="competitor", date="2026-06-24", dr_cr="CR", amount=88_000.0, currency="HKD",
                 desc="INWARD CREDIT  KIN HING ENTERPRISE LTD", ref=""),
        ],
    ),
    # 8 — TT, OUT, TRICKY: ref+amount+name all match but posted 14 days after doc date
    dict(
        file="tt_0008", type="TT", lang="en", direction="OUT",
        letterhead=("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行"),
        reference="TTHK-2606-3301", date="2026-06-01",
        amount=58_400.0, currency="HKD", fx_rate=None, amount_local=None,
        remitter_o=GAINWISE_EN, remitter_n="Gainwise Trading HK",
        beneficiary_o="寧波海通機械設備有限公司", beneficiary_n="Ningbo Haitong Machinery Equipment",
        remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
        beneficiary_bank="Bank of China, Ningbo (中国银行宁波分行)",
        purpose="Deposit for machinery order (PO GW-4455)",
        expected=dict(status="Flagged", trick="ref+amount match but 14 days out, outside 7-day window"),
        bank_lines=[dict(role="match", date="2026-06-15", dr_cr="DR",
                         amount=58_400.0, currency="HKD",
                         desc="TT  NINGBO HAITONG MACHINERY EQUIP CO  PO GW4455",
                         ref="TTHK26063301")],
    ),
    # 9 — TT, OUT, TRICKY: genuinely unmatched (payment not in statement)
    dict(
        file="tt_0009", type="TT", lang="en", direction="OUT",
        letterhead=("The Hongkong and Shanghai Banking Corporation Ltd.", "香港上海滙豐銀行"),
        reference="TTHK-2606-3390", date="2026-06-28",
        amount=15_000.0, currency="USD", fx_rate=None, amount_local=None,
        remitter_o=GAINWISE_EN, remitter_n="Gainwise Trading HK",
        beneficiary_o="蘇州新能源科技有限公司", beneficiary_n="Suzhou New Energy Technology",
        remitting_bank="The Hongkong and Shanghai Banking Corporation Ltd.",
        beneficiary_bank="China Construction Bank, Suzhou (中国建设银行苏州分行)",
        purpose="Advance payment for solar components (PO GW-4512)",
        expected=dict(status="Unmatched", trick="no corresponding bank line exists"),
        bank_lines=[],   # intentionally none
    ),
    # 10 — LC, import, OUT, Japanese supplier via LC, mixed EN/JP, USD, clean
    dict(
        file="lc_0010", type="LC", lang="ja", direction="OUT",
        letterhead=("Bank of China (Hong Kong) Limited", "中國銀行(香港)"),
        reference="LC-BOCHK-77120", date="2026-06-14",
        amount=95_000.0, currency="USD", fx_rate=None, amount_local=None,
        remitter_o=GAINWISE_EN, remitter_n="Gainwise Trading HK",
        beneficiary_o="三田電機部品株式会社", beneficiary_n="Mita Electric Components",
        remitting_bank="中國銀行(香港) (Bank of China Hong Kong)",
        beneficiary_bank="Mizuho Bank, Ltd. / みずほ銀行",
        purpose="輸入信用状決済 / Import LC settlement — electronic modules (PO GW-4478)",
        expected=dict(status="Matched", trick=None),
        bank_lines=[dict(role="match", date="2026-06-16", dr_cr="DR",
                         amount=95_000.0, currency="USD",
                         desc="IMPORT LC SETTLEMENT  MITA ELEC COMPONENTS  PO GW4478",
                         ref="LC77120")],
    ),
]

# Decoy / noise statement lines (real accounts are full of unrelated traffic)
DECOYS = [
    dict(date="2026-06-08", dr_cr="CR", amount=12_500.0, currency="HKD",
         desc="INWARD FPS PAYMENT  WONG TAI SIN TRADING CO", ref=""),
    dict(date="2026-06-09", dr_cr="DR", amount=4_280.0, currency="HKD",
         desc="AUTOPAY  CLP POWER HK  ELECTRICITY", ref="CLP0609"),
    dict(date="2026-06-13", dr_cr="DR", amount=68_000.0, currency="HKD",
         desc="RENT PAYMENT  KWAI CHUNG GODOWN LTD  JUN2026", ref=""),
    dict(date="2026-06-19", dr_cr="CR", amount=8_900.0, currency="USD",
         desc="INWARD TT  SUNRISE IMPORTS LLC  INV 5521", ref="TT88213"),
    dict(date="2026-06-23", dr_cr="DR", amount=15_750.0, currency="HKD",
         desc="PAYROLL BATCH  JUN2026", ref=""),
    dict(date="2026-06-24", dr_cr="DR", amount=44_000.0, currency="CNY",
         desc="电汇汇出 深圳市宏图物流有限公司 运费", ref="LG20260624"),
    dict(date="2026-06-26", dr_cr="CR", amount=30_000.0, currency="USD",
         desc="INWARD TT  PACIFIC RESELLERS PTE  DEPOSIT", ref="TT90011"),
    dict(date="2026-06-27", dr_cr="DR", amount=2_150.0, currency="HKD",
         desc="BANK CHARGES  TT COMMISSION JUN2026", ref=""),
]

# --------------------------------------------------------------------------- #
# Currency formatting
# --------------------------------------------------------------------------- #
SYMBOL = {"USD": "US$", "HKD": "HK$", "CNY": "RMB ", "JPY": "JPY "}
def money(amount: float, currency: str) -> str:
    if currency == "JPY":
        return f"{SYMBOL[currency]}{amount:,.0f}"
    return f"{SYMBOL.get(currency, currency + ' ')}{amount:,.2f}"

# --------------------------------------------------------------------------- #
# Document rendering  (portrait A4 @ ~150 dpi -> 1240 x 1754 px)
# --------------------------------------------------------------------------- #
W, H = 1240, 1754
MX   = 96                      # left/right margin

def wrap(draw, text, font, max_w):
    """Greedy wrap; splits on spaces if present, else per-character (CJK)."""
    if not text:
        return [""]
    words = text.split(" ")
    if len(words) == 1:                       # no spaces -> per-char (CJK)
        words = list(text)
        joiner = ""
    else:
        joiner = " "
    lines, cur = [], ""
    for w in words:
        trial = w if not cur else cur + joiner + w
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines

def render_doc(d) -> Image.Image:
    lang = d["lang"]
    vf, vfb = val_font(lang), val_font_b(lang)
    img = Image.new("RGB", (W, H), PAPER)
    dr  = ImageDraw.Draw(img)

    # ---- outer frame ----
    dr.rectangle([40, 40, W - 40, H - 40], outline=LINE, width=2)

    # ---- letterhead ----
    bank_en, bank_local = d["letterhead"]
    dr.rectangle([40, 40, W - 40, 150], fill=(238, 241, 248))
    dr.text((MX, 66), bank_en, font=F("latb", 30), fill=BANKC)
    dr.text((MX, 108), bank_local, font=F("zh", 26), fill=BANKC)
    dr.text((W - MX, 74), "SWIFT: HSBCHKHHHKH", font=F("mono", 18), fill=GREY, anchor="ra")
    dr.text((W - MX, 104), "www.example-bank.com", font=F("lat", 18), fill=GREY, anchor="ra")

    # ---- title ----
    y = 182
    if d["type"] == "TT":
        title_en = "TELEGRAPHIC TRANSFER ADVICE"
        title_lo = {"ja": "海外送金 通知書", "zh": "電匯通知書", "en": "電匯通知書 / 电汇通知书"}[lang]
    else:
        title_en = "DOCUMENTARY CREDIT ADVICE"
        title_lo = {"ja": "信用状 通知書", "zh": "信用證通知書", "en": "信用證通知書 / 信用证通知书"}[lang]
    dr.text((MX, y), title_en, font=F("latb", 34), fill=INK)
    dr.text((MX, y + 44), title_lo, font=F("zh" if lang != "ja" else "ja", 26), fill=GREY)
    # advice meta (right)
    dr.text((W - MX, y + 4), f"Advice No.  {d['reference']}", font=F("mono", 20), fill=INK, anchor="ra")
    dr.text((W - MX, y + 34), f"Value Date  {d['date']}", font=F("mono", 20), fill=INK, anchor="ra")
    dr.text((W - MX, y + 64), f"Currency    {d['currency']}", font=F("mono", 20), fill=INK, anchor="ra")
    y += 108
    dr.line([MX, y, W - MX, y], fill=LINE, width=2)
    y += 26

    # ---- key/value rows ----
    label_w = 300
    val_x   = MX + label_w
    val_w   = (W - MX) - val_x

    def row(label_en, label_lo, value, big=False, mono=False, vlang=None):
        nonlocal y
        lf = F("zh", 20)   # YaHei: renders the "EN / 中文" mixed label line correctly
        dr.text((MX, y), label_en, font=lf, fill=GREY)
        if label_lo:
            dr.text((MX, y + 24), label_lo, font=F("zh", 19), fill=LINE)
        # value
        if mono:
            f = F("mono", 26 if big else 22)
        else:
            use = val_font_b(vlang) if (big and vlang) else (vfb if big else (val_font(vlang) if vlang else vf))
            f = F(use, 30 if big else 23)
        vlines = wrap(dr, str(value), f, val_w)
        yy = y
        for ln in vlines:
            dr.text((val_x, yy), ln, font=f, fill=INK)
            yy += (f.size + 8)
        y = max(y + 52, yy + 8)

    amt_str = money(d["amount"], d["currency"])
    row("AMOUNT / 金額", "", amt_str, big=True, mono=True)
    if d["fx_rate"]:
        row("FX RATE / 匯率", "", f"1 {d['currency']} = {d['fx_rate']:.4f} HKD", mono=True)
        row("HKD EQUIVALENT", "港幣等值", money(d["amount_local"], "HKD"), mono=True)

    row("REMITTER / 匯款人", "付款方", d["remitter_o"],
        vlang=("ja" if _has_ja(d['remitter_o']) else ("zh" if _has_cjk(d['remitter_o']) else "en")))
    row("BENEFICIARY / 收款人", "收款方", d["beneficiary_o"],
        vlang=("ja" if _has_ja(d['beneficiary_o']) else ("zh" if _has_cjk(d['beneficiary_o']) else "en")))
    row("REMITTING BANK", "匯出銀行", d["remitting_bank"],
        vlang=("zh" if _has_cjk(d['remitting_bank']) else "en"))
    row("BENEFICIARY BANK", "收款銀行", d["beneficiary_bank"],
        vlang=("ja" if _has_ja(d['beneficiary_bank']) else ("zh" if _has_cjk(d['beneficiary_bank']) else "en")))
    ref_label = "LC NUMBER" if d["type"] == "LC" else "OUR REFERENCE"
    row(f"{ref_label} / 編號", "", d["reference"], mono=True)
    row("VALUE DATE / 起息日", "", d["date"], mono=True)
    row("PURPOSE / 匯款用途", "附言", d["purpose"],
        vlang=("ja" if _has_ja(d['purpose']) else ("zh" if _has_cjk(d['purpose']) else "en")))

    # ---- narrative block ----
    y += 8
    dr.line([MX, y, W - MX, y], fill=LINE, width=2)
    y += 22
    narr = {
        "en": "This advice confirms the above instruction has been processed by the Bank. "
              "Please verify all details and notify the Bank of any discrepancy within 14 days.",
        "zh": "茲通知上述指示已由本行處理。請核對所有資料，如有不符，請於十四日內通知本行。",
        "ja": "上記の指示は当行にて処理されました。内容をご確認のうえ、相違がある場合は14日以内に当行までご連絡ください。",
    }[lang]
    nf = F(vf, 20)
    for ln in wrap(dr, narr, nf, W - 2 * MX):
        dr.text((MX, y), ln, font=nf, fill=GREY)
        y += nf.size + 8

    # ---- footer + bank chop ----
    dr.text((MX, H - 150), "This is a computer-generated advice and does not require a signature.",
            font=F("lat", 17), fill=LINE)
    dr.text((MX, H - 124), f"Ref: {d['reference']}   |   Page 1 of 1",
            font=F("mono", 17), fill=LINE)
    _stamp(img, d)
    return _scanify(img)

def _stamp(img, d):
    """Round bank chop, semi-transparent, rotated."""
    s = 250
    chop = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    cd = ImageDraw.Draw(chop)
    cd.ellipse([8, 8, s - 8, s - 8], outline=STAMP + (200,), width=5)
    cd.ellipse([26, 26, s - 26, s - 26], outline=STAMP + (200,), width=2)
    lbl = "PROCESSED" if d["direction"] == "OUT" else "RECEIVED"
    cd.text((s // 2, s // 2 - 34), lbl, font=F("latb", 26), fill=STAMP + (220,), anchor="mm")
    cd.text((s // 2, s // 2), d["date"], font=F("mono", 20), fill=STAMP + (220,), anchor="mm")
    cd.text((s // 2, s // 2 + 30), "銀行專用章", font=F("zh", 22), fill=STAMP + (220,), anchor="mm")
    cd = chop.rotate(-14, resample=Image.BICUBIC, expand=True)
    img.paste(cd, (W - 380, H - 470), cd)

def _scanify(img):
    """Light scan realism: tiny skew + faint grain. Kept mild so text stays crisp."""
    ang = random.uniform(-0.7, 0.7)
    img = img.rotate(ang, resample=Image.BICUBIC, expand=False, fillcolor=PAPER)
    if HAVE_NUMPY:
        arr = np.asarray(img).astype(np.int16)
        noise = np.random.normal(0, 4.0, arr.shape).astype(np.int16)
        arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr, "RGB")
    return img

def _has_cjk(s: str) -> bool:
    return any("㐀" <= c <= "鿿" for c in s)
def _has_ja(s: str) -> bool:
    return any(("぀" <= c <= "ヿ") for c in s)   # hiragana/katakana

# --------------------------------------------------------------------------- #
# Bank statement builder
# --------------------------------------------------------------------------- #
def build_statement():
    """Collect all bank lines (matches + competitors + decoys), sort by date,
    assign IDs, compute per-currency running balance. Returns (rows, gt_line_map)."""
    raw = []
    gt_line_map = {}   # (file, role, date, amount) tag -> filled with assigned id later
    for d in DOCS:
        for bl in d["bank_lines"]:
            raw.append(dict(bl, _src=d["file"], _role=bl["role"]))
    for x in DECOYS:
        raw.append(dict(x, _src="decoy", _role="decoy"))

    # stable sort by date (Timsort keeps insertion order for equal dates)
    raw.sort(key=lambda r: r["date"])

    opening = {"HKD": 1_250_000.0, "USD": 300_000.0, "CNY": 800_000.0, "JPY": 12_000_000.0}
    bal = dict(opening)
    rows = []
    for i, r in enumerate(raw, start=1):
        bl_id = f"BL{i:04d}"
        cur = r["currency"]
        debit  = r["amount"] if r["dr_cr"] == "DR" else None
        credit = r["amount"] if r["dr_cr"] == "CR" else None
        bal[cur] += (credit or 0) - (debit or 0)
        rows.append({
            "Bank Ref": r["ref"],
            "Post Date": r["date"],
            "Value Date": r["date"],
            "Transaction Details": r["desc"],
            "Debit": f"{debit:,.2f}" if debit is not None else "",
            "Credit": f"{credit:,.2f}" if credit is not None else "",
            "Ccy": cur,
            "Balance": f"{bal[cur]:,.2f}",
            "_bl_id": bl_id,          # kept for ground-truth wiring; dropped from output
            "_src": r["_src"],
            "_role": r["_role"],
        })
        if r["_src"] != "decoy":
            gt_line_map[(r["_src"], r["_role"], r["date"], r["amount"])] = bl_id
    return rows, gt_line_map

# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    print("Rendering documents ...")
    for d in DOCS:
        img = render_doc(d)
        png = os.path.join(DOC_PNG, d["file"] + ".png")
        pdf = os.path.join(DOC_PDF, d["file"] + ".pdf")
        img.save(png, "PNG")
        # wrap PNG as a single-page A4 PDF (behaves like a scanned PDF)
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_image(fitz.Rect(0, 0, 595, 842), filename=png)
        doc.save(pdf); doc.close()
        print(f"  {d['file']:10s}  {d['type']:2s} {d['lang']} {d['direction']:3s}  "
              f"{money(d['amount'], d['currency']):>16s}  -> {d['expected']['status']}")

    print("\nBuilding bank statement ...")
    rows, gt_line_map = build_statement()

    import pandas as pd
    df = pd.DataFrame(rows)
    public_cols = ["Bank Ref", "Post Date", "Value Date", "Transaction Details",
                   "Debit", "Credit", "Ccy", "Balance"]
    out = df[public_cols].copy()
    xlsx = os.path.join(DATA, "bank_statement.xlsx")
    csv  = os.path.join(DATA, "bank_statement.csv")
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xw:
        out.to_excel(xw, index=False, sheet_name="Statement")
    out.to_csv(csv, index=False, encoding="utf-8-sig")
    print(f"  {len(out)} statement lines -> bank_statement.xlsx / .csv")

    # ---- ground truth (answer key; NOT fed to extractor) ----
    print("\nWriting ground_truth.json ...")
    gt = {"account_holder": GAINWISE_EN, "currency_opening": True, "documents": []}
    for d in DOCS:
        matched_ids, competitor_ids = [], []
        for bl in d["bank_lines"]:
            bid = gt_line_map.get((d["file"], bl["role"], bl["date"], bl["amount"]))
            if bl["role"] == "match":
                matched_ids.append(bid)
            else:
                competitor_ids.append(bid)
        gt["documents"].append({
            "source_file": d["file"] + ".pdf",
            "document_type": d["type"],
            "language": d["lang"],
            "direction": d["direction"],
            "expected_fields": {
                "reference_number": d["reference"],
                "transaction_date": d["date"],
                "amount": d["amount"],
                "currency": d["currency"],
                "fx_rate": d["fx_rate"],
                "amount_local": d["amount_local"],
                "remitter_normalized": d["remitter_n"],
                "beneficiary_normalized": d["beneficiary_n"],
            },
            "expected_reconciliation": {
                "status": d["expected"]["status"],
                "trick": d["expected"]["trick"],
                "matched_bank_line_ids": matched_ids,
                "competitor_bank_line_ids": competitor_ids,
            },
        })
    with open(os.path.join(DATA, "ground_truth.json"), "w", encoding="utf-8") as f:
        json.dump(gt, f, ensure_ascii=False, indent=2)

    # also dump the id-annotated statement for our own verification
    df[public_cols + ["_bl_id", "_src", "_role"]].to_csv(
        os.path.join(DATA, "_statement_annotated.csv"), index=False, encoding="utf-8-sig")

    n_match = sum(x["expected"]["status"] == "Matched" for x in DOCS)
    n_flag  = sum(x["expected"]["status"] == "Flagged" for x in DOCS)
    n_un    = sum(x["expected"]["status"] == "Unmatched" for x in DOCS)
    print(f"\nDone. {len(DOCS)} documents  |  expected: {n_match} Matched / "
          f"{n_flag} Flagged / {n_un} Unmatched")
    print(f"Output in: {DATA}")

if __name__ == "__main__":
    main()
