"""Бюті-план, складений у CRM: шапка (дата консультації, лікар, місце, діагноз, анамнез, заключення, тип мімічної
активності, скарги), послуги й засоби догляду з прайсу/каталогу, порядок позицій (переставляти), дати процедур
(від дати консультації за інтервалами або вручну) і PDF у двох варіантах:
• short — коротко на друк (А4, одна сторінка): пацієнт, лікар, процедури з датами й цінами, домашній догляд, сума;
• full — повний: усе вище + діагноз, анамнез, заключення, тип мімічної активності, схема догляду.
Назва PDF — «ПІП телефон.pdf».
Медичні поля (діагноз, анамнез) редагують і бачать лише користувачі з правом «медичні дані»; у Telegram/SMS не йдуть."""
from __future__ import annotations

import io
import re
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import BeautyPlan, CbService, Patient, PlanItem, Product

MIMIC_TYPES = ["Гіпомімічний", "Нормомімічний", "Гіпермімічний", "Змішаний (асиметрична міміка)"]
PLACE_DEFAULT = "MOLODIST, Київ, вул. Князя Романа Мстиславича, 28А"
USAGE = {"morning": "ранок", "evening": "вечір"}


def ordered(plan: BeautyPlan) -> list[PlanItem]:
    return sorted(plan.items, key=lambda i: (i.pos if i.pos is not None else 10_000 + (i.id or 0), i.id or 0))


def _renumber(plan: BeautyPlan) -> None:
    for n, it in enumerate(ordered(plan)):
        it.pos = n


def create(db: Session, patient: Patient, doctor_id: int | None) -> BeautyPlan:
    pl = BeautyPlan(patient_id=patient.id, doctor_id=doctor_id, title="Бюті-план", session_at=datetime.now(),
                    status="active", place=PLACE_DEFAULT, built_in_crm=True, total_planned=0)
    db.add(pl)
    db.commit()
    return pl


def recalc_dates(plan: BeautyPlan, start: date | None = None) -> None:
    """Дати процедур по черзі: перша — дата консультації (або start), кожна наступна = попередня + інтервал попередньої."""
    d = start or (plan.session_at.date() if plan.session_at else date.today())
    prev = None
    for it in ordered(plan):
        if it.kind != "procedure":
            continue
        if prev is not None:            # курс попередньої процедури: к-сть × інтервал
            d = d + timedelta(days=int(prev.interval_days or 0) * max(1, prev.qty or 1))
        it.plan_date = d
        prev = it


def move(plan: BeautyPlan, item_id: int, delta: int) -> None:
    items = ordered(plan)
    idx = next((i for i, x in enumerate(items) if x.id == item_id), None)
    if idx is None:
        return
    j = max(0, min(len(items) - 1, idx + delta))
    items[idx], items[j] = items[j], items[idx]
    for n, it in enumerate(items):
        it.pos = n


def _num(v, cast=float):
    s = str(v or "").replace(",", ".").replace(" ", "").strip()
    if not s:
        return None
    try:
        return cast(float(s))
    except ValueError:
        return None


def _date(v) -> date | None:
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def save(db: Session, plan: BeautyPlan, form, medical: bool, is_doctor_user: bool) -> dict:
    """Зберегти шапку й позиції з форми редактора. Повертає зміни для журналу дій."""
    ch: dict = {}

    def setf(field, val):
        if getattr(plan, field) != val:
            ch[field] = [str(getattr(plan, field))[:80] if getattr(plan, field) is not None else None, str(val)[:80] if val is not None else None]
            setattr(plan, field, val)

    sa = _date(form.get("session_at"))
    if sa:
        t = plan.session_at.time() if plan.session_at else datetime.now().time().replace(second=0, microsecond=0)
        setf("session_at", datetime.combine(sa, t))
    for f, lim in (("complaints", 2000), ("conclusion", 4000), ("place", 200), ("title", 200), ("routine_comment", 2000)):
        if f in form:
            setf(f, (str(form.get(f) or "").strip()[:lim] or None))
    if "mimic_type" in form:
        mt = str(form.get("mimic_type") or "").strip()[:60] or None
        setf("mimic_type", mt)
    if medical:
        for f in ("diagnosis", "anamnesis"):
            if f in form:
                setf(f, str(form.get(f) or "").strip()[:4000] or None)
    if not is_doctor_user and str(form.get("doctor_id") or "").isdigit():
        setf("doctor_id", int(form.get("doctor_id")))
    if form.get("status") in ("active", "completed", "cancelled"):
        setf("status", form.get("status"))

    for it in list(plan.items):
        if form.get(f"del_{it.id}"):
            ch[f"-{it.name[:40]}"] = ["позиція", "видалено"]
            plan.items.remove(it)
            continue
        nm = " ".join(str(form.get(f"name_{it.id}") or "").split())[:300]
        if nm and nm != it.name:
            it.name = nm
        for f, cast in (("unit_price", float), ("qty", int), ("interval_days", int), ("supply_days", int)):
            v = _num(form.get(f"{f}_{it.id}"), cast)
            if v is not None and v >= 0 and getattr(it, f) != v:
                setattr(it, f, max(1, v) if f == "qty" else v)
        if f"date_{it.id}" in form:
            it.plan_date = _date(form.get(f"date_{it.id}"))
        if f"note_{it.id}" in form:
            it.note = str(form.get(f"note_{it.id}") or "").strip()[:300] or None
        it.total = (it.qty or 1) * (it.unit_price or 0)

    # нові позиції
    pos = max([i.pos or 0 for i in plan.items] + [0]) + 1
    for k_, n_, p_, q_, iv_ in zip(form.getlist("new_kind"), form.getlist("new_name"), form.getlist("new_price"),
                                   form.getlist("new_qty"), form.getlist("new_interval")):
        n_ = " ".join(str(n_ or "").split())[:300]
        if not n_:
            continue
        kind = "product" if k_ == "product" else "procedure"
        q = max(1, _num(q_, int) or 1)
        pr = _num(p_)
        prod = svc = None
        if kind == "product":
            prod = db.scalar(select(Product).where(Product.name == n_).limit(1))
            if pr is None and prod:
                pr = prod.price or prod.price_manual
        else:
            svc = db.scalar(select(CbService).where(CbService.name == n_).limit(1))
            if pr is None and svc:
                pr = svc.price
        pr = float(pr or 0)
        iv = _num(iv_, int)
        it = PlanItem(kind=kind, name=n_, qty=q, unit_price=pr, total=q * pr, manual_done=0, pos=pos,
                      product_id=prod.id if prod else None,
                      interval_days=iv if kind == "procedure" else None, supply_days=iv if kind == "product" else None,
                      volume=(getattr(prod, "volume", None) if prod else None))
        plan.items.append(it)
        pos += 1
        ch[f"+{n_[:40]}"] = [None, f"{q} × {pr:g}"]

    _renumber(plan)
    act = str(form.get("action") or "")
    m = re.match(r"(up|down)_(\d+)$", act)
    if m:
        move(plan, int(m.group(2)), -1 if m.group(1) == "up" else 1)
    if act == "dates" or (m and form.get("auto_dates")):
        recalc_dates(plan)
    plan.total_planned = round(sum((i.qty or 1) * (i.unit_price or 0) for i in plan.items), 2)
    db.commit()
    return ch


# ---------------- PDF ----------------
def filename(plan: BeautyPlan) -> str:
    p = plan.patient
    name = re.sub(r"[\\/:*?\"<>|]+", " ", (p.full_name if p else "Пацієнт") or "Пацієнт").strip()
    phone = re.sub(r"\D+", "", (p.phone if p else "") or "")
    return f"{name} {phone}".strip() + ".pdf"


def _uah(v) -> str:
    return f"{(v or 0):,.0f} ₴".replace(",", " ")


def pdf(plan: BeautyPlan, variant: str = "short", show_medical: bool = True) -> bytes:
    """PDF бюті-плану за брендбуком (короткий на друк / повний) — див. plan_pdf."""
    from . import plan_pdf
    return plan_pdf.build(plan, variant, show_medical, filename(plan)[:-4])
