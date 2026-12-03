"""Фінанси як у CleverBox: фіноперації, продажі (за день і за період), нарахування й взаєморозрахунки по з/п,
баланси й бонуси пацієнтів. Дані — чеки CleverBox (Check), виписки monobank (BankTxn) і ручні операції CRM (FinOp)."""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (BankTxn, Check, Doctor, FinOp, Patient, SalaryAdj, SalaryRule, Supplier, SyncState)

EXPENSE_CATS = ["Зарплата", "Оренда", "Комунальні послуги", "Закупівля товару", "Витратні матеріали", "Маркетинг і реклама",
                "Податки й збори", "Банк і еквайринг", "Обладнання й ремонт", "Навчання", "Господарські витрати", "Інше"]
INCOME_CATS = ["Внесення в касу", "Повернення від постачальника", "Інше надходження"]
NON_MONEY = ("бонус", "баланс", "депозит", "сертиф", "абонем", "подар")      # оплата не грошима
ITEM_TYPES = {"service": "Послуги", "product": "Товари", "certificate": "Сертифікати", "subscription": "Абонементи", "topup": "Поповнення балансу"}



def _to_local(v: datetime) -> datetime:
    """created_at у БД — UTC (datetime.utcnow) → київський час для журналу."""
    from datetime import timezone
    from zoneinfo import ZoneInfo
    from ..config import settings
    return v.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(settings.timezone)).replace(tzinfo=None)

def is_money(payment_name: str | None) -> bool:
    n = (payment_name or "").lower()
    return not any(w in n for w in NON_MONEY)


def item_name(it: dict) -> str:
    for k in ("item_name", "name", "service_name", "product_name", "title", "good_name"):
        if it.get(k):
            return str(it[k])
    return "—"


def item_amount(it: dict) -> float:
    try:
        return float(it.get("payd_amount") if it.get("payd_amount") not in (None, "") else (it.get("total") or 0))
    except (TypeError, ValueError):
        return 0.0


def _range(d_from: date, d_to: date):
    return datetime.combine(d_from, datetime.min.time()), datetime.combine(d_to, datetime.max.time())


def checks(db: Session, d_from: date, d_to: date) -> list[Check]:
    from . import autonomy
    a, b = _range(d_from, d_to)
    b = autonomy.cb_until(db, b)                    # автономний режим: чеки CleverBox — лише до дати переходу
    return db.scalars(select(Check).where(Check.deleted.is_(False), Check.date >= a, Check.date <= b)
                      .order_by(Check.date.desc())).all()


def _patients(db: Session, ids) -> dict[int, Patient]:
    ids = [i for i in set(ids) if i]
    return {p.id: p for p in db.scalars(select(Patient).where(Patient.id.in_(ids or [0])))}


# ---------------- журнал фіноперацій: лише CRM і CleverBox ----------------

KIND_LABELS = {"income": "Дохід", "expense": "Витрата", "transfer": "Переміщення", "storno": "Сторно"}


@dataclass
class J:
    src: str                 # crm | cb
    num: str                 # «#32263» / «CRM-15»
    at: datetime
    kind: str                # income | expense | transfer | storno
    amount: float
    who: str = ""
    who_link: str | None = None
    basis: str = ""
    article: str = ""
    filial: str = ""
    account: str = ""
    vid: str = ""
    author: str = ""
    comment: str = ""
    money: bool = True
    id: int | None = None
    storned: bool = False
    deleted: bool = False
    is_storno: bool = False
    sale_id: int | None = None       # чек каси CRM (Ч-…)
    can_refund: bool = False         # чек можна відмінити (повернення) — «×» у журналі
    test: bool = False               # тестовий чек (тестовий режим)
    no_fee: bool = False             # надходження без комісії банку

    @property
    def sign(self) -> int:
        return 1 if self.kind == "income" else (-1 if self.kind in ("expense", "storno") else 0)


def journal(db: Session, d_from: date, d_to: date, users: dict | None = None, archive: bool = False) -> list[J]:
    from ..models import CbFinOp
    users = users or {}
    a, b = _range(d_from, d_to)
    out: list[J] = []
    if not archive:
        cb_days = set()
        for x in db.scalars(select(CbFinOp).where(CbFinOp.at >= a, CbFinOp.at <= b)):
            cb_days.add(x.at.date())
            out.append(J("cb", f"#{x.id}" if x.id > 0 else "—", x.at, x.kind, x.amount, who=x.counterparty or "",
                         basis=x.basis or "", article=x.article or "", filial=x.filial or "", account=x.account or "",
                         vid=x.vid or "", author=x.author or "", comment=x.comment or "", money=x.kind != "transfer"))
        cs = [c for c in checks(db, d_from, d_to) if c.date.date() not in cb_days]   # дні без журналу CleverBox — з чеків
        pats = _patients(db, [c.patient_id for c in cs])
        for c in cs:
            p = pats.get(c.patient_id)
            for pay in c.payments or [{"payment_name": "—", "amount": c.amount}]:
                amt = float(pay.get("amount") or 0)
                if not amt:
                    continue
                name = pay.get("payment_name") or "—"
                out.append(J("cb", f"#{c.id}", c.date, "income" if amt > 0 else "expense", abs(amt),
                             who=p.full_name if p else "—", who_link=f"/patients/{p.id}" if p else None, basis=f"Продаж #{c.id}",
                             article="Оплата послуг, товарів", account=name, vid=name, author=c.author or "",
                             money=is_money(name)))
    if not archive:                                     # продажі в CRM (каса)
        from ..models import Sale
        for s in db.scalars(select(Sale).where(Sale.at >= a, Sale.at <= b, Sale.status.notin_(("awaiting", "cancelled")))):
            _test = False                                    # чеки тестового режиму — реальні продажі (без фіскалізації): рахуються скрізь
            who = s.patient.full_name if s.patient else "—"
            link = f"/patients/{s.patient_id}" if s.patient_id else None
            for p in s.payments:
                money = p.method not in ("Бонуси", "Сертифікат", "Рахунок пацієнта", "Абонемент")
                out.append(J("crm", f"Ч-{s.id}", s.at, "income", p.amount, who=who, who_link=link, basis=f"Продаж CRM #{s.id}",
                             article="Оплата послуг, товарів", account=p.method, vid=p.method, author=users.get(s.created_by, ""),
                             money=money, sale_id=s.id, can_refund=s.status == "paid", test=_test, comment="тестовий чек" if _test else ""))
                if s.status == "refunded" and s.refunded_at:
                    out.append(J("crm", f"Ч-{s.id}", s.refunded_at, "expense", p.amount, who=who, who_link=link,
                                 basis=f"Повернення чека #{s.id}", article="Повернення коштів", account=p.method,
                                 comment=s.refund_reason or "", money=money, sale_id=s.id, test=_test))
    q = select(FinOp).where(FinOp.day >= d_from, FinOp.day <= d_to)
    q = q.where(FinOp.deleted_at.is_not(None)) if archive else q.where(FinOp.deleted_at.is_(None))
    ops = db.scalars(q).all()
    storned = {x.storno_of for x in db.scalars(select(FinOp).where(FinOp.storno_of.is_not(None), FinOp.deleted_at.is_(None)))}
    docs = {d.id: d.name for d in db.scalars(select(Doctor))}
    for x in ops:
        who = x.counterparty or (docs.get(x.doctor_id, "") if x.doctor_id else "")
        basis = f"сторно CRM-{x.storno_of}" if x.storno_of else (f"зарплата за {x.salary_month}" if x.salary_month else "")
        at = datetime.combine(x.day, _to_local(x.created_at).time()) if x.created_at else datetime.combine(x.day, datetime.min.time())
        out.append(J("crm", f"CRM-{x.id}", at, x.kind, x.amount, who=who, basis=basis, article=x.category,
                     account=x.cashbox or "", vid=x.cashbox_to or "", author=users.get(x.created_by, ""), comment=x.comment or "",
                     money=x.kind != "transfer", id=x.id, storned=x.id in storned, deleted=bool(x.deleted_at),
                     is_storno=bool(x.storno_of), no_fee=bool(getattr(x, "no_fee", False))))
    out.sort(key=lambda r: r.at, reverse=True)
    return out


def journal_totals(rows: list[J], exclude_income: set[str] | None = None) -> dict:
    """exclude_income — статті, які не рахуються в дохід (Налаштування → Звіти), напр. «Внесення коштів в касу»."""
    ex = exclude_income or set()
    t = {"income": 0.0, "expense": 0.0, "transfer": 0.0, "non_money": 0.0, "excluded": 0.0, "n": len(rows)}
    for r in rows:
        if r.kind == "transfer":
            t["transfer"] += r.amount
        elif r.kind == "income" and r.article.strip().lower() in ex:
            t["excluded"] += r.amount
        elif not r.money:
            t["non_money"] += r.amount
        elif r.kind == "income":
            t["income"] += r.amount
        else:
            t["expense"] += r.amount
    t["net"] = round(t["income"] - t["expense"], 2)
    return t


# ---------------- продажі ----------------

def sales_summary(cs: list[Check]) -> dict:
    s = {"revenue": 0.0, "discount": 0.0, "n": len(cs), "by_type": defaultdict(float), "by_pay": defaultdict(float),
         "by_staff": defaultdict(lambda: {"services": 0.0, "products": 0.0, "n": 0, "pn": 0}), "money": 0.0,
         "services": defaultdict(lambda: {"qty": 0.0, "sum": 0.0, "staff": set()}),
         "products": defaultdict(lambda: {"qty": 0.0, "sum": 0.0, "staff": set()})}
    for c in cs:
        s["revenue"] += c.amount or 0
        s["discount"] += c.discount or 0
        for it in c.items or []:
            amt = item_amount(it)
            t = ITEM_TYPES.get(it.get("item_type"), "Інше")
            s["by_type"][t] += amt
            st = it.get("initiator_name") or c.author or "—"
            q = float(it.get("quantity") or 1)
            if it.get("item_type") == "service":
                s["by_staff"][st]["services"] += amt
                s["by_staff"][st]["n"] += int(q)
            elif it.get("item_type") == "product":
                s["by_staff"][st]["products"] += amt
                s["by_staff"][st]["pn"] += int(q)
            if it.get("item_type") in ("service", "product"):
                g = s["services" if it["item_type"] == "service" else "products"][item_name(it)]
                g["qty"] += q
                g["sum"] += amt
                g["staff"].add(st)
        for pay in c.payments or []:
            s["by_pay"][pay.get("payment_name") or "—"] += float(pay.get("amount") or 0)
            if is_money(pay.get("payment_name")):
                s["money"] += float(pay.get("amount") or 0)
    s["avg"] = round(s["revenue"] / s["n"], 2) if s["n"] else 0
    s["by_type"] = dict(sorted(s["by_type"].items(), key=lambda kv: -kv[1]))
    s["by_pay"] = dict(sorted(s["by_pay"].items(), key=lambda kv: -kv[1]))
    s["by_staff"] = dict(sorted(s["by_staff"].items(), key=lambda kv: -(kv[1]["services"] + kv[1]["products"])))
    for k in ("services", "products"):
        s[k] = {n: {**v, "staff": ", ".join(sorted(v["staff"]))} for n, v in sorted(s[k].items(), key=lambda kv: -kv[1]["sum"])}
    return s


class CrmCheck:
    """Продаж каси CRM у вигляді чека CleverBox — щоб рахувати разом у «Продажі за день / Продажі»."""
    def __init__(self, sale, docs: dict, users: dict, revenue: bool = False):
        self.sale, self.crm = sale, True
        self.id, self.date, self.amount, self.discount = f"Ч-{sale.id}", sale.at, sale.total, sale.discount
        self.patient_id, self.author, self.deleted = sale.patient_id, users.get(sale.created_by, ""), False
        its = [i for i in sale.items if not (revenue and i.kind == "topup")]      # поповнення балансу — аванс, не виручка
        if revenue:
            self.amount = round(float(sale.total or 0) - sum(float(i.total or 0) for i in sale.items if i.kind == "topup"), 2)
        self.items = [{"item_type": i.kind if i.kind in ITEM_TYPES else "other", "item_name": i.name, "payd_amount": i.total,
                       "quantity": i.qty, "initiator_name": docs.get(i.doctor_id) or users.get(sale.created_by, "")} for i in its]
        self.payments = [{"payment_name": p.method, "amount": p.amount} for p in sale.payments]
        self.fis = fiscal_state(sale)


def fiscal_state(sale) -> dict:
    """Стан фіскалізації чека каси CRM для списків: ok | test | norro | error | none (+ підказка й посилання на чек)."""
    f = sale.fiscal if isinstance(sale.fiscal, dict) else {}
    if f.get("fiscal_code"):
        return {"k": "ok", "t": "Фіскалізовано", "h": f"Чек № {f.get('fiscal_code')}" + (f" · {f.get('rro_name')}" if f.get("rro_name") else ""),
                "url": f.get("url")}
    if f.get("test_sale"):
        return {"k": "test", "t": "Тест", "h": "Тестовий чек — без фіскалізації"}
    if f.get("skipped"):
        return {"k": "norro", "t": "Без РРО", "h": "Оплата сертифікатом / бонусами — чек не потрібен"}
    if f.get("no_rro"):
        return {"k": "norro", "t": "Без РРО", "h": "Обрано «Без РРО» (готівка)"}
    if f.get("error"):
        return {"k": "error", "t": "Помилка", "h": "Checkbox: " + str(f.get("error"))[:200]}
    return {"k": "none", "t": "Не фіскалізовано", "h": "Чек не відправлено в Checkbox — відкрийте чек і фіскалізуйте"}


def crm_checks(db: Session, d_from: date, d_to: date, paid_only: bool = True, revenue: bool = False) -> list:
    from ..models import Sale, User
    a, b = _range(d_from, d_to)
    q = select(Sale).where(Sale.at >= a, Sale.at <= b)
    if paid_only:
        q = q.where(Sale.status == "paid")
    docs = {d.id: d.name for d in db.scalars(select(Doctor))}
    users = {u.id: u.name for u in db.scalars(select(User))}
    out = [CrmCheck(s, docs, users, revenue) for s in db.scalars(q.order_by(Sale.at.desc()))]
    return [c for c in out if c.items or c.amount] if revenue else out


def revenue_checks(db: Session, a: datetime, b: datetime) -> list:
    """Чеки для виручки/звітів: CleverBox; в автономному режимі — CleverBox до дати переходу + каса CRM з неї."""
    from . import autonomy
    out = list(db.scalars(select(Check).where(Check.deleted.is_(False), Check.date >= a, Check.date <= autonomy.cb_until(db, b))))
    s = autonomy.since(db)
    if s:
        a2 = max(a, datetime.combine(s, datetime.min.time()))
        if a2 <= b:
            out += crm_checks(db, a2.date(), b.date(), revenue=True)
    return out


def fiscal_counts(cs: list) -> dict:
    out = {"ok": 0, "norro": 0, "problem": 0, "cb": 0, "problem_sum": 0.0}
    for c in cs:
        k = (getattr(c, "fis", None) or {}).get("k")
        if k is None:
            out["cb"] += 1
        elif k == "ok":
            out["ok"] += 1
        elif k in ("error", "none"):
            out["problem"] += 1
            out["problem_sum"] = round(out["problem_sum"] + float(c.amount or 0), 2)
        else:
            out["norro"] += 1
    return out


def all_checks(db: Session, d_from: date, d_to: date) -> list:
    """Чеки CleverBox + продажі каси CRM (оплачені), новіші — першими."""
    return sorted(list(checks(db, d_from, d_to)) + crm_checks(db, d_from, d_to), key=lambda c: c.date, reverse=True)


def sales_rows(db: Session, cs: list[Check], q: str = "", staff: str = "") -> list[dict]:
    pats = _patients(db, [c.patient_id for c in cs])
    ql = (q or "").strip().lower()
    out = []
    for c in cs:
        p = pats.get(c.patient_id)
        items = [{"name": item_name(it), "type": ITEM_TYPES.get(it.get("item_type"), "Інше"), "qty": it.get("quantity") or 1,
                  "amount": item_amount(it), "staff": it.get("initiator_name") or ""} for it in c.items or []]
        if staff and not any(staff == i["staff"] for i in items) and staff != (c.author or ""):
            continue
        if ql and not (p and __import__("app.services.search", fromlist=["x"]).match(ql, p.full_name)) and ql not in str(c.id) and \
                not any(ql in i["name"].lower() for i in items) and ql not in ((p.phone or "") if p else ""):
            continue
        out.append({"check": c, "patient": p, "lines": items, "pays": c.payments or [], "fis": getattr(c, "fis", None)})
    return out


# ---------------- зарплата ----------------

def month_key(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def month_bounds(key: str) -> tuple[date, date]:
    y, m = int(key[:4]), int(key[5:7])
    start = date(y, m, 1)
    end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    return start, end


def months_between(a: str, b: str) -> list[str]:
    out, y, m = [], int(a[:4]), int(a[5:7])
    while f"{y}-{m:02d}" <= b:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def payroll_start(db: Session) -> str:
    st = db.get(SyncState, "payroll_start")
    return st.value if st and st.value else month_key(date.today())


def set_payroll_start(db: Session, key: str) -> None:
    st = db.get(SyncState, "payroll_start") or SyncState(key="payroll_start")
    st.value, st.updated_at = key, datetime.utcnow()
    db.merge(st)
    db.commit()


def _staff_sales(db: Session, d_from: date, d_to: date, doctors: list[Doctor]) -> dict[tuple[str, int], dict]:
    """(місяць, лікар) → послуги / товари з чеків (за initiator_name позиції)."""
    from ..integrations.cleverbox import match_doctor
    out: dict = defaultdict(lambda: {"services": 0.0, "products": 0.0, "n": 0})
    cache: dict[str, Doctor | None] = {}
    for c in checks(db, d_from, d_to):
        mk = month_key(c.date.date())
        for it in c.items or []:
            nm = it.get("initiator_name") or ""
            if nm not in cache:
                cache[nm] = match_doctor(nm, doctors)
            d = cache[nm]
            if not d:
                continue
            a = out[(mk, d.id)]
            if it.get("item_type") == "service":
                a["services"] += item_amount(it)
                a["n"] += int(it.get("quantity") or 1)
            elif it.get("item_type") == "product":
                a["products"] += item_amount(it)
    from .sales import staff_totals                     # + продажі в CRM
    for k, v in staff_totals(db, d_from, d_to).items():
        a = out[k]
        for kk in ("services", "products", "n"):
            a[kk] += v[kk]
    return out


def _staff_lines(db: Session, d_from: date, d_to: date, doctors: list[Doctor]) -> tuple[dict, dict]:
    """Позиції чеків для окладів: (місяць, лікар) → [позиції] і місяць → [усі позиції клініки]."""
    from ..integrations.cleverbox import match_doctor
    from ..models import Sale
    by_doc: dict = defaultdict(list)
    clinic: dict = defaultdict(list)
    cache: dict = {}
    from .service_costs import Costs
    sc = Costs(db)

    def with_cost(ln: dict) -> dict:                  # собівартість послуги на позицію: з техкарти / фіксована
        if ln["type"] == "service":
            tc, fx = sc.of(ln["name"])
            q = ln.get("qty") or 1
            ln["cost_tc"], ln["cost_fx"] = round(tc * q, 2), round(fx * q, 2)
        return ln

    def f(v):
        try:
            return float(v or 0)
        except (TypeError, ValueError):
            return 0.0
    for c in checks(db, d_from, d_to):
        mk, day = month_key(c.date.date()), c.date.date()
        for it in c.items or []:
            qty = f(it.get("quantity")) or 1
            paid = item_amount(it)
            ln = {"day": day, "type": it.get("item_type") or "service", "name": item_name(it), "qty": qty, "paid": paid,
                  "cost": (f(it.get("price")) * qty) or paid, "category": it.get("category_name") or it.get("category") or "",
                  "brand": it.get("brand_name") or it.get("brand") or "", "disc": f(it.get("discount")) > 0,
                  "at": c.date, "ref": f"чек CleverBox {c.id}"}
            with_cost(ln)
            clinic[mk].append(ln)
            nm = it.get("initiator_name") or ""
            if nm not in cache:
                cache[nm] = match_doctor(nm, doctors)
            if cache[nm]:
                by_doc[(mk, cache[nm].id)].append(ln)
    a, b = _range(d_from, d_to)
    from .techcards import cost_by_service
    from ..models import Appointment as _Ap
    for s in db.scalars(select(Sale).where(Sale.status == "paid", Sale.at >= a, Sale.at <= b)):
        mk, day = month_key(s.at.date()), s.at.date()
        from .techcards import sale_service_costs
        vcost = sale_service_costs(db, s)                 # фактичні витратні візитів чека → собівартість послуги
        for it in s.items:
            ln = {"day": day, "type": {"certificate": "certificate"}.get(it.kind, it.kind), "name": it.name, "qty": it.qty or 1,
                  "paid": it.total, "cost": round((it.price or 0) * (it.qty or 1), 2), "category": it.category or "", "brand": "",
                  "disc": bool(it.discount), "at": s.at, "ref": f"чек CRM Ч-{s.id}"}
            with_cost(ln)
            if it.kind == "service" and vcost.get(it.ref_id):
                ln["cost_tc"] = round(vcost[it.ref_id].pop(0), 2)        # з витратних візиту, не з норми
            clinic[mk].append(ln)
            if it.doctor_id:
                by_doc[(mk, it.doctor_id)].append(ln)
    return by_doc, clinic


def payroll(db: Session, month: str, upto_from: str | None = None) -> list[dict]:
    """Нарахування за місяць (і, якщо upto_from, — по всіх місяцях з upto_from для взаєморозрахунків)."""
    doctors = db.scalars(select(Doctor).order_by(Doctor.name)).all()
    rules = {r.doctor_id: r for r in db.scalars(select(SalaryRule))}
    months = months_between(upto_from, month) if upto_from else [month]
    d_from, _ = month_bounds(months[0])
    _, d_to = month_bounds(month)
    sales = _staff_sales(db, d_from, d_to, doctors)
    adjs = defaultdict(list)
    for a in db.scalars(select(SalaryAdj).where(SalaryAdj.month.in_(months))):
        adjs[(a.month, a.doctor_id)].append(a)
    from . import salary_plans as spl
    plans = {d.id: spl.by_name(db, (d.extra or {}).get("salary")) for d in doctors}
    plans = {k: v for k, v in plans.items() if v}
    lines, clinic, shifts_ = ({}, {}, {})
    if plans:
        from .schedule import shifts as _shifts
        lines, clinic = _staff_lines(db, d_from, d_to, doctors)
        shifts_ = _shifts(db, d_from, d_to)
    rows = []
    today_ = date.today()
    for d in doctors:
        r = rules.get(d.id)
        pl = plans.get(d.id)
        if not r and not pl and not d.active:
            continue
        per = {}
        for mk in months:
            s = sales.get((mk, d.id), {"services": 0.0, "products": 0.0, "n": 0})
            if pl:
                lns = lines.get((mk, d.id), [])
                # ставка — лише за графіком і лише за зміни, що вже настали (майбутні зміни місяця наперед не нараховуються)
                days = {dd for (did, dd) in shifts_ if did == d.id and month_key(dd) == mk and dd <= today_}
                hours = sum(sh.minutes for (did, dd), sh in shifts_.items() if did == d.id and month_key(dd) == mk and dd <= today_) / 60
                res = spl.accrue(pl, lns, days, hours, clinic.get(mk, []))
                adj = sum(x.amount for x in adjs.get((mk, d.id), []))
                per[mk] = {"services": round(s["services"], 2), "products": round(s["products"], 2), "n": s["n"], "base": res["fixed"],
                           "from_services": res["comm_services"], "from_products": round(res["comm"] - res["comm_services"] + res["turn"], 2),
                           "adj": round(adj, 2), "adjs": adjs.get((mk, d.id), []), "accrued": round(res["total"] + adj, 2),
                           "plan": res, "days": len(days)}
                continue
            base = (r.base or 0) if r else 0
            ps = (r.pct_services or 0) if r else 0
            pp = (r.pct_products or 0) if r else 0
            adj = sum(x.amount for x in adjs.get((mk, d.id), []))
            acc = round(base + s["services"] * ps / 100 + s["products"] * pp / 100 + adj, 2)
            per[mk] = {"services": round(s["services"], 2), "products": round(s["products"], 2), "n": s["n"], "base": base,
                       "from_services": round(s["services"] * ps / 100, 2), "from_products": round(s["products"] * pp / 100, 2),
                       "adj": round(adj, 2), "adjs": adjs.get((mk, d.id), []), "accrued": acc}
        cur = per[month]
        if not r and not pl and not cur["services"] and not cur["products"] and not d.active \
                and not any(v["accrued"] or v["adj"] for v in per.values()):
            continue                                         # активні співробітники — завжди (взаєморозрахунки по всіх)
        rows.append({"doctor": d, "rule": r, "plan": pl, "m": cur, "per": per})
    return rows


def paid_salary(db: Session, months: list[str]) -> dict[tuple[str, int], float]:
    out: dict = defaultdict(float)
    from .fin_articles import salary_names
    for x in db.scalars(select(FinOp).where(FinOp.deleted_at.is_(None), FinOp.category.in_(salary_names(db)),
                                            FinOp.doctor_id.is_not(None))):
        mk = x.salary_month or month_key(x.day)
        if mk in months:
            out[(mk, x.doctor_id)] += x.amount if x.kind == "expense" else -x.amount
    return out


def manual_accruals(db: Session, months: list[str]) -> dict[tuple[str, int], dict]:
    """(місяць, співробітник) → нараховане ВРУЧНУ: рядки документів «Нарахування зарплати», переведені «На баланс»
    (місяць — за кінцем періоду документа), і коригування «＋ Нарахувати» / «− Утримати». Автоматичного розрахунку тут немає."""
    from ..models import PayrollDoc
    from .payroll_docs import line_posted
    out: dict = {}

    def cell(mk, did):
        return out.setdefault((mk, did), {"services": 0.0, "products": 0.0, "n": 0, "base": 0.0, "from_services": 0.0, "from_products": 0.0,
                                          "corr": 0.0, "adj": 0.0, "adjs": [], "accrued": 0.0, "days": 0, "lines": []})
    for doc in db.scalars(select(PayrollDoc).where(PayrollDoc.deleted_at.is_(None))):
        mk = month_key(doc.d_to)
        if mk not in months:
            continue
        for ln in doc.lines:
            if not line_posted(ln):
                continue
            c, det = cell(mk, ln.doctor_id), ln.detail or {}
            fx, cs = float(det.get("fixed") or 0), float(det.get("comm_services") or 0)
            cp = float(det.get("comm_products") or 0) + float(det.get("turn") or 0)
            c["base"] += fx
            c["from_services"] += cs
            c["from_products"] += cp
            c["corr"] += float(ln.amount or 0) - (fx + cs + cp)          # сума, виправлена вручну в документі
            c["services"] += float(det.get("services") or 0)
            c["products"] += float(det.get("products") or 0)
            c["days"] += int(ln.days or 0)
            c["accrued"] += float(ln.amount or 0)
            c["lines"].append((doc, ln))
    for a in db.scalars(select(SalaryAdj).where(SalaryAdj.month.in_(months))):
        c = cell(a.month, a.doctor_id)
        c["adjs"].append(a)
        c["adj"] += a.amount
        c["accrued"] += a.amount
    for c in out.values():
        for k in ("base", "from_services", "from_products", "corr", "adj", "accrued", "services", "products"):
            c[k] = round(c[k], 2)
    return out


def settlements(db: Session, month: str) -> list[dict]:
    """Взаєморозрахунки: борг на початок + нараховано вручну (документи «На баланс» і коригування) − виплачено."""
    from . import salary_plans as spl
    start = min(payroll_start(db), month)
    months = months_between(start, month)
    acc = manual_accruals(db, months)
    paid = paid_salary(db, months)
    empty = {"services": 0.0, "products": 0.0, "n": 0, "base": 0.0, "from_services": 0.0, "from_products": 0.0, "corr": 0.0,
             "adj": 0.0, "adjs": [], "accrued": 0.0, "days": 0, "lines": []}
    has = {did for (_, did) in acc} | {did for (_, did) in paid}
    out = []
    for d in db.scalars(select(Doctor).order_by(Doctor.name)):
        if not d.active and d.id not in has:
            continue
        per = {mk: acc.get((mk, d.id), empty) for mk in months}
        opening = round(sum(per[mk]["accrued"] - paid.get((mk, d.id), 0) for mk in months[:-1]), 2)
        a, pd = per[month]["accrued"], round(paid.get((month, d.id), 0), 2)
        out.append({"doctor": d, "rule": None, "plan": spl.by_name(db, (d.extra or {}).get("salary")), "m": per[month], "per": per,
                    "opening": opening, "accrued": a, "paid": pd, "closing": round(opening + a - pd, 2)})
    return out


# ---------------- баланси й бонуси ----------------

def balances(db: Session, q: str = "") -> list[Patient]:
    rows = db.scalars(select(Patient).where(Patient.cb_balance.is_not(None), Patient.cb_balance != 0)).all()
    ql = q.strip().lower()
    if ql:
        rows = [p for p in rows if ql in p.full_name.lower() or ql in (p.phone or "")]
    return sorted(rows, key=lambda p: -(p.cb_balance or 0))


def bonuses(db: Session, d_from: date, d_to: date, q: str = "") -> dict:
    holders = db.scalars(select(Patient).where(Patient.cb_bonus.is_not(None), Patient.cb_bonus > 0)).all()
    ql = q.strip().lower()
    if ql:
        holders = [p for p in holders if ql in p.full_name.lower() or ql in (p.phone or "")]
    spends = []
    cs = checks(db, d_from, d_to)
    pats = _patients(db, [c.patient_id for c in cs])
    for c in cs:
        for pay in c.payments or []:
            if "бонус" in (pay.get("payment_name") or "").lower():
                p = pats.get(c.patient_id)
                if ql and not (p and __import__("app.services.search", fromlist=["x"]).patient(ql, p)):
                    continue
                spends.append({"at": c.date, "patient": p, "amount": float(pay.get("amount") or 0), "check": c.id,
                               "total": c.amount, "name": pay.get("payment_name")})
    return {"holders": sorted(holders, key=lambda p: -(p.cb_bonus or 0)), "spends": spends,
            "total": round(sum(p.cb_bonus or 0 for p in holders), 2), "spent": round(sum(x["amount"] for x in spends), 2)}
