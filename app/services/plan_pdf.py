"""PDF бюті-плану за брендбуком MOLODIST: короткий (на друк пацієнту) і повний (з анамнезом, діагнозом, заключенням).

Шрифти: Belleza — лише слово MOLODIST (розрідка 0.16em); Montserrat — заголовки великими й цифри; Open Sans — текст.
Кольори: крем #F7F4F0, грейдж #E9E5DF, графіт #2A2430, глибокий фіолетовий #3B3050, лаванда #E4DEEF.
"""
from __future__ import annotations

import io
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Flowable, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle

FONTS = Path(__file__).resolve().parent.parent / "static" / "fonts" / "pdf"
GRAPH, DEEP, MUT, LAV, LAV2, CREAM, GREIGE, WHITE = (colors.HexColor(x) for x in
                                                     ("#2A2430", "#3B3050", "#8A8496", "#E4DEEF", "#C9BFE6", "#F7F4F0", "#E9E5DF", "#FFFFFF"))
PAGE_W, PAGE_H = A4
MX = 18 * mm                    # бічні поля
W = PAGE_W - 2 * MX
USAGE = {"morning": "ранок", "evening": "вечір"}
ADDRESS = "Київ, вул. Князя Романа Мстиславича, 28А"
TAGLINE = "МЕДИЧНИЙ ПРОСТІР ЕСТЕТИКИ ТА ПРОФІЛАКТИКИ"


def _fonts() -> None:
    if "MlBelleza" in pdfmetrics.getRegisteredFontNames():
        return
    for name, file in (("MlBelleza", "Belleza-Regular.ttf"), ("MlHead", "Montserrat-SemiBold.ttf"), ("MlHeadB", "Montserrat-Bold.ttf"),
                       ("MlNum", "Montserrat-Regular.ttf"), ("MlText", "OpenSans-Regular.ttf"), ("MlTextB", "OpenSans-SemiBold.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFont(TTFont("MlFallback", str(FONTS / "DejaVuSans.ttf")))
    _CMAP.update(pdfmetrics.getFont("MlText").face.charToGlyph.keys())


def _uah(v) -> str:
    return f"{(v or 0):,.0f}".replace(",", " ") + " ₴"


_CMAP: set[int] = set()


def _esc(t) -> str:
    """Екранування + запасний шрифт для знаків, яких немає в Open Sans (→, ₴, ✓ …), щоб не лишалось порожніх місць."""
    out = []
    for ch in str(t or ""):
        if ch == "&":
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif ch == "\n":
            out.append("<br/>")
        elif _CMAP and ord(ch) > 0x2000 and ord(ch) not in _CMAP:
            out.append(f'<font name="MlFallback">{ch}</font>')
        else:
            out.append(ch)
    return "".join(out)


class Caps(Flowable):
    """Рядок великими літерами з розрідкою (заголовок секції) і тонкою лавандовою лінією до краю."""
    def __init__(self, text: str, size: float = 8.6, color=DEEP, space: float = 1.5, rule: bool = True, font: str = "MlHead", before: float = 13, after: float = 6):
        super().__init__()
        self.text, self.size, self.color, self.space, self.rule, self.font, self.before, self.after = text.upper(), size, color, space, rule, font, before, after

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.before + self.size + self.after

    def draw(self):
        c = self.canv
        y = self.after
        c.setFont(self.font, self.size)
        c.setFillColor(self.color)
        c.drawString(0, y, self.text, charSpace=self.space)
        if self.rule:
            tw = c.stringWidth(self.text, self.font, self.size) + self.space * len(self.text)
            c.setStrokeColor(LAV2)
            c.setLineWidth(0.6)
            c.line(tw + 8, y + self.size * 0.32, self.aw, y + self.size * 0.32)


class Dot(Flowable):
    """Номер процедури в лавандовому колі."""
    def __init__(self, n: int, d: float = 15):
        super().__init__()
        self.n, self.d = str(n), d

    def wrap(self, aw, ah):
        return self.d, self.d

    def draw(self):
        c = self.canv
        c.setFillColor(LAV)
        c.circle(self.d / 2, self.d / 2, self.d / 2, stroke=0, fill=1)
        c.setFillColor(DEEP)
        c.setFont("MlHeadB", 7.6)
        c.drawCentredString(self.d / 2, self.d / 2 - 2.7, self.n)


def _st() -> dict:
    return {
        "t": ParagraphStyle("t", fontName="MlText", fontSize=9.4, textColor=GRAPH, leading=13.6),
        "tb": ParagraphStyle("tb", fontName="MlTextB", fontSize=9.6, textColor=GRAPH, leading=13.2),
        "mut": ParagraphStyle("mut", fontName="MlText", fontSize=8.2, textColor=MUT, leading=11),
        "lbl": ParagraphStyle("lbl", fontName="MlHead", fontSize=6.6, textColor=MUT, leading=9),
        "val": ParagraphStyle("val", fontName="MlTextB", fontSize=9.6, textColor=GRAPH, leading=12.6),
        "num": ParagraphStyle("num", fontName="MlNum", fontSize=9.4, textColor=GRAPH, leading=13, alignment=2),
        "numc": ParagraphStyle("numc", fontName="MlNum", fontSize=9.2, textColor=GRAPH, leading=13, alignment=1),
        "th": ParagraphStyle("th", fontName="MlHead", fontSize=6.6, textColor=MUT, leading=9),
        "thr": ParagraphStyle("thr", fontName="MlHead", fontSize=6.6, textColor=MUT, leading=9, alignment=2),
        "thc": ParagraphStyle("thc", fontName="MlHead", fontSize=6.6, textColor=MUT, leading=9, alignment=1),
        "name": ParagraphStyle("name", fontName="MlHeadB", fontSize=17, textColor=GRAPH, leading=21),
        "fine": ParagraphStyle("fine", fontName="MlText", fontSize=7.6, textColor=MUT, leading=10.4),
        "tw": ParagraphStyle("tw", fontName="MlText", fontSize=9.2, textColor=colors.HexColor("#DAD3EA"), leading=13),
        "twn": ParagraphStyle("twn", fontName="MlNum", fontSize=9.4, textColor=WHITE, leading=13, alignment=2),
        "twl": ParagraphStyle("twl", fontName="MlHead", fontSize=8, textColor=WHITE, leading=18),
        "twt": ParagraphStyle("twt", fontName="MlHeadB", fontSize=15, textColor=WHITE, leading=18, alignment=2),
    }


def _spaced(c, x, y, text, font, size, space, color, right=False):
    c.setFont(font, size)
    c.setFillColor(color)
    if right:
        x -= c.stringWidth(text, font, size) + space * (len(text) - 1)
    c.drawString(x, y, text, charSpace=space)


def build(plan, variant: str = "short", show_medical: bool = True, filename: str = "Бюті-план") -> bytes:
    from .plan_builder import PLACE_DEFAULT, ordered
    _fonts()
    st = _st()
    full = variant == "full"
    p = plan.patient
    pname = (p.full_name if p else "") or "Пацієнт"
    P = lambda txt, s="t": Paragraph(_esc(txt), st[s])                    # noqa: E731
    L = lambda txt: Paragraph(_esc(txt).upper(), st["lbl"])               # noqa: E731

    HEAD1, HEADN, FOOT = 40 * mm, 17 * mm, 15 * mm

    def first_page(c, doc):
        c.saveState()
        c.setFillColor(CREAM)
        c.rect(0, PAGE_H - HEAD1, PAGE_W, HEAD1, stroke=0, fill=1)
        c.setFillColor(DEEP)
        c.rect(0, PAGE_H - 2.2 * mm, PAGE_W, 2.2 * mm, stroke=0, fill=1)
        _spaced(c, MX, PAGE_H - 21 * mm, "MOLODIST", "MlBelleza", 27, 27 * 0.16, DEEP)
        _spaced(c, MX + 0.5, PAGE_H - 27.5 * mm, TAGLINE, "MlHead", 5.6, 1.15, MUT)
        _spaced(c, PAGE_W - MX, PAGE_H - 17.5 * mm, "БЮТІ-ПЛАН", "MlHeadB", 12.5, 2.4, GRAPH, right=True)
        sub = ("ПОВНА ВЕРСІЯ" if full else "ІНДИВІДУАЛЬНА ПРОГРАМА") + (f"  ·  {plan.session_at:%d.%m.%Y}" if plan.session_at else "")
        _spaced(c, PAGE_W - MX, PAGE_H - 23.5 * mm, sub, "MlHead", 6.4, 1.1, MUT, right=True)
        _foot(c, doc)
        c.restoreState()

    def later_page(c, doc):
        c.saveState()
        _spaced(c, MX, PAGE_H - 11.5 * mm, "MOLODIST", "MlBelleza", 12, 12 * 0.16, DEEP)
        _spaced(c, PAGE_W - MX, PAGE_H - 11.2 * mm, f"БЮТІ-ПЛАН  ·  {pname.upper()}"[:70], "MlHead", 6.4, 1.0, MUT, right=True)
        c.setStrokeColor(GREIGE)
        c.setLineWidth(0.6)
        c.line(MX, PAGE_H - 14 * mm, PAGE_W - MX, PAGE_H - 14 * mm)
        _foot(c, doc)
        c.restoreState()

    def _foot(c, doc):
        c.setStrokeColor(GREIGE)
        c.setLineWidth(0.6)
        c.line(MX, 11.5 * mm, PAGE_W - MX, 11.5 * mm)
        c.setFont("MlText", 7.2)
        c.setFillColor(MUT)
        c.drawString(MX, 7.6 * mm, f"MOLODIST · {ADDRESS}")
        c.drawRightString(PAGE_W - MX, 7.6 * mm, f"стор. {doc.page}")

    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, title=filename, author="MOLODIST", leftMargin=MX, rightMargin=MX)
    doc.addPageTemplates([
        PageTemplate(id="first", frames=[Frame(MX, FOOT, W, PAGE_H - HEAD1 - FOOT - 4 * mm, 0, 0, 0, 0, id="f1")], onPage=first_page, autoNextPageTemplate="later"),
        PageTemplate(id="later", frames=[Frame(MX, FOOT, W, PAGE_H - HEADN - FOOT - 4 * mm, 0, 0, 0, 0, id="fn")], onPage=later_page)])

    story: list = [Spacer(1, 4), L("Пацієнт"), Spacer(1, 2), P(pname, "name"), Spacer(1, 9)]
    meta = [("Дата консультації", plan.session_at.strftime("%d.%m.%Y") if plan.session_at else "—"),
            ("Лікар", plan.doctor.name if plan.doctor else "—"), ("Телефон", (p.phone if p else "") or "—")]
    if full:
        meta += [("Місце", plan.place or PLACE_DEFAULT), ("Тип мімічної активності", plan.mimic_type or "—")]
    cells = [[L(k), Spacer(1, 2), P(v, "val")] for k, v in meta]
    rows = [cells[:3]] + ([cells[3:] + [""]] if len(cells) > 3 else [])
    mt = Table(rows, colWidths=[W / 3] * 3)
    mt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CREAM), ("ROUNDEDCORNERS", [7, 7, 7, 7]), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 11), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]
                           + ([("SPAN", (1, 1), (2, 1))] if len(rows) > 1 else [])))
    story.append(mt)

    def text_block(title, body):
        if body and str(body).strip():
            story.extend([Caps(title), P(str(body).strip())])
    text_block("Скарги й побажання", plan.complaints)
    if full and show_medical:
        text_block("Анамнез", plan.anamnesis)
        text_block("Діагноз", plan.diagnosis)
    if full:
        text_block("Заключення лікаря", plan.conclusion)

    items = ordered(plan)
    procs = [i for i in items if i.kind == "procedure"]
    prods = [i for i in items if i.kind == "product"]
    base = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (-1, 0), (-1, -1), 0), ("TOPPADDING", (0, 1), (-1, -1), 7), ("BOTTOMPADDING", (0, 1), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, 0), 0), ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, GRAPH), ("LINEBELOW", (0, 1), (-1, -2), 0.5, GREIGE)]
    if procs:
        rows = [[P("", "th"), P("ПРОЦЕДУРА", "th"), P("ДАТА", "thc"), P("ІНТЕРВАЛ", "thc"), P("К-СТЬ", "thc"), P("СУМА", "thr")]]
        for n, i in enumerate(procs, 1):
            nm = [P(i.name, "tb")] + ([P(i.note, "mut")] if full and i.note else [])
            rows.append([Dot(n), nm, P(i.plan_date.strftime("%d.%m.%Y") if i.plan_date else "—", "numc"),
                         P(f"{i.interval_days} дн." if i.interval_days else "—", "numc"), P(str(i.qty or 1), "numc"),
                         P(_uah((i.qty or 1) * (i.unit_price or 0)), "num")])
        cw = [8 * mm, 0, 23 * mm, 21 * mm, 14 * mm, 27 * mm]
        cw[1] = W - sum(cw)
        t = Table(rows, colWidths=cw, repeatRows=1)
        t.setStyle(TableStyle(base))
        story.extend([Caps("Процедури"), t])
    if prods:
        rows = [[P("ЗАСІБ", "th"), P("КОЛИ", "thc"), P("ВИСТАЧАЄ НА", "thc"), P("К-СТЬ", "thc"), P("СУМА", "thr")]]
        for i in prods:
            use = " · ".join(USAGE.get(u, u) for u in (i.usage or []))
            nm = [P(i.name + (f" · {i.volume}" if i.volume else ""), "tb")] + ([P(i.note, "mut")] if full and i.note else [])
            rows.append([nm, P(use or "—", "numc"), P(f"{i.supply_days} дн." if i.supply_days else "—", "numc"), P(str(i.qty or 1), "numc"),
                         P(_uah((i.qty or 1) * (i.unit_price or 0)), "num")])
        cw = [0, 27 * mm, 25 * mm, 14 * mm, 27 * mm]
        cw[0] = W - sum(cw)
        t = Table(rows, colWidths=cw, repeatRows=1)
        t.setStyle(TableStyle(base))
        story.extend([Caps("Домашній догляд"), t])
    if plan.routine_comment and str(plan.routine_comment).strip():
        rc = Table([[[L("Рекомендації до домашнього догляду"), Spacer(1, 3), P(str(plan.routine_comment).strip())]]], colWidths=[W])
        rc.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), CREAM), ("ROUNDEDCORNERS", [7, 7, 7, 7]), ("LEFTPADDING", (0, 0), (-1, -1), 11),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 11), ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
        story.extend([Spacer(1, 10), rc])

    tot_p = sum((i.qty or 1) * (i.unit_price or 0) for i in procs)
    tot_c = sum((i.qty or 1) * (i.unit_price or 0) for i in prods)
    trows = []
    if procs:
        trows.append([P(f"Процедури · {len(procs)}", "tw"), P(_uah(tot_p), "twn")])
    if prods:
        trows.append([P(f"Домашній догляд · {len(prods)}", "tw"), P(_uah(tot_c), "twn")])
    trows.append([Paragraph("РАЗОМ ЗА ПЛАНОМ", st["twl"]), P(_uah(tot_p + tot_c), "twt")])
    tw = 88 * mm
    tt = Table(trows, colWidths=[tw - 36 * mm, 36 * mm])
    n = len(trows) - 1
    tt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), DEEP), ("ROUNDEDCORNERS", [8, 8, 8, 8]), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 13), ("RIGHTPADDING", (0, 0), (-1, -1), 13),
                            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ("TOPPADDING", (0, 0), (-1, 0), 11), ("TOPPADDING", (0, n), (-1, n), 9), ("BOTTOMPADDING", (0, n), (-1, n), 12)]
                           + ([("LINEABOVE", (0, n), (-1, n), 0.5, colors.HexColor("#6B5F85"))] if n else [])))
    note = P("Ціни дійсні на дату складання плану. План складено лікарем MOLODIST за результатами консультації; за потреби лікар коригує "
             "його на наступних візитах.", "fine")
    wrap = Table([[note, tt]], colWidths=[W - tw - 8 * mm, tw + 8 * mm])
    wrap.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("LEFTPADDING", (1, 0), (1, 0), 8 * mm), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    tail: list = [Spacer(1, 16), wrap]
    if full:
        sig = Table([[P("Лікар", "mut"), "", "", P("Пацієнт", "mut"), ""],
                     [P(plan.doctor.name if plan.doctor else "", "t"), "", "", P(pname, "t"), ""]],
                    colWidths=[W * 0.22, W * 0.2, W * 0.06, W * 0.32, W * 0.2])
        sig.setStyle(TableStyle([("LINEBELOW", (1, 1), (1, 1), 0.6, GRAPH), ("LINEBELOW", (4, 1), (4, 1), 0.6, GRAPH), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
        tail += [Spacer(1, 22), sig]
    story.append(KeepTogether(tail))
    doc.build(story)
    return buf.getvalue()
