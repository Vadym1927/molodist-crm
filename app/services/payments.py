"""Оплати постачальникам: рознесення платежу на поставки (кілька складів однієї накладної) і товари.

Група оплати = одна накладна постачальника: StockDoc.pay_group (кілька документів — по складах) або сам документ.
Платіж ділиться між документами пропорційно неоплаченому залишку, а в документі — між рядками пропорційно сумі рядка.
Автоматичне зіставлення платежу monobank: постачальник за IBAN / ЄДРПОУ / назвою, далі № накладної в призначенні
платежу або точна сума неоплаченої групи. Невпевнені збіги не рознесуться — їх видно в списку «Платежі»."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from ..models import StockDoc, StockDocLine, PaymentAlloc, BankTxn, Supplier
from ..parsers.observ import norm

TOL = 1.0      # ₴ — допуск на копійки / комісію
PREPAY_DAYS = 14     # платіж може бути раніше накладної не більше ніж на стільки днів
POSTPAY_DAYS = 120   # і пізніше неї — не більше ніж на стільки


def in_window(pay_day, doc_day) -> bool:
    """Чи може платіж від pay_day стосуватися накладної від doc_day."""
    if not pay_day or not doc_day:
        return True
    d = (pay_day - doc_day).days
    return -PREPAY_DAYS <= d <= POSTPAY_DAYS


def rejected_keys(txn: BankTxn) -> set[str]:
    return {k for k in (txn.rejected or "").split("|") if k}


def reject(txn: BankTxn, keys) -> None:
    """Запамʼятати: цей платіж не стосується цих накладних — автоматика їх більше не пропонує."""
    ks = rejected_keys(txn) | {k for k in keys if k}
    txn.rejected = "|".join(sorted(ks))[:500]


def line_sum(ln: StockDocLine) -> float:
    return round((ln.qty or 0) * (ln.unit_cost or 0), 2)


def doc_total(doc: StockDoc) -> float:
    return round(sum(line_sum(ln) for ln in doc.lines), 2)


def paid_map(db: Session, doc_ids: list[int]) -> dict[int, float]:
    if not doc_ids:
        return {}
    return {d: float(s or 0) for d, s in db.execute(select(PaymentAlloc.doc_id, func.sum(PaymentAlloc.amount))
                                                   .where(PaymentAlloc.doc_id.in_(doc_ids)).group_by(PaymentAlloc.doc_id))}


def pay_state(total: float, paid: float) -> str:
    if total <= TOL:
        return "none"
    if paid >= total - TOL:
        return "paid"
    return "partial" if paid > TOL else "unpaid"


PAY_LABELS = {"paid": "оплачено", "partial": "частково", "unpaid": "не оплачено", "none": "—"}


@dataclass
class Group:
    key: str
    supplier: str | None
    ext_no: str | None
    date: object
    docs: list = field(default_factory=list)
    total: float = 0.0
    paid: float = 0.0

    @property
    def left(self) -> float:
        return round(max(self.total - self.paid, 0), 2)

    @property
    def state(self) -> str:
        return pay_state(self.total, self.paid)

    @property
    def label(self) -> str:
        whs = ", ".join(sorted({d.wh_to or "" for d in self.docs}))
        return f"{self.date:%d.%m.%Y} · {self.supplier or '—'} · №{self.ext_no or self.docs[0].number} · {whs}"


def group_key(doc: StockDoc) -> str:
    """Одна накладна = одна група: спільний pay_group, або той самий постачальник + № накладної + дата
    (поставку, внесену окремими документами на різні склади, оплачують одним платежем)."""
    if doc.pay_group:
        return doc.pay_group
    no = re.sub(r"[\s№#]+", "", (doc.ext_no or "")).lower()
    if no and doc.supplier and doc.doc_date:
        return f"inv:{doc.supplier.strip().lower()}|{no}|{doc.doc_date:%Y-%m-%d}"
    return f"doc:{doc.id}"


def groups(db: Session, supplier: str | None = None, only_open: bool = False) -> list[Group]:
    q = select(StockDoc).where(StockDoc.kind == "supply", StockDoc.status != "cancelled")
    docs = db.scalars(q.order_by(StockDoc.doc_date.desc(), StockDoc.id.desc())).all()
    docs = [d for d in docs if not d.consign and not d.no_pay]   # без оплати (подарунок) — не борг; під реалізацію — платимо за звітами реалізації, не за накладною
    if supplier:                       # у Python: SQLite lower() не знає кирилиці
        docs = [d for d in docs if (d.supplier or "").lower() == supplier.lower()]
    paid = paid_map(db, [d.id for d in docs])
    out: dict[str, Group] = {}
    for d in docs:
        g = out.setdefault(group_key(d), Group(group_key(d), d.supplier, d.ext_no, d.doc_date))
        g.docs.append(d)
        g.total = round(g.total + doc_total(d), 2)
        g.paid = round(g.paid + paid.get(d.id, 0), 2)
    res = list(out.values())
    return [g for g in res if g.left > TOL] if only_open else res


def find_group(db: Session, key: str) -> Group | None:
    return next((g for g in groups(db) if g.key == key), None)


MODE_LABELS = {"auto": "🤖 авто · monobank", "mono_manual": "🏦 monobank · вручну", "manual": "✋ вручну"}


def modes_map(db: Session, doc_ids: list[int]) -> dict[int, dict[str, float]]:
    """Документ → {режим: сума} (auto / mono_manual / manual)."""
    out: dict[int, dict[str, float]] = {}
    if not doc_ids:
        return out
    for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.doc_id.in_(doc_ids))):
        m = out.setdefault(a.doc_id, {})
        m[a.mode] = round(m.get(a.mode, 0) + (a.amount or 0), 2)
    return out


def allocate(db: Session, g: Group, amount: float, txn: BankTxn | None = None, fop: str | None = None,
             user_id: int | None = None) -> float:
    """Розносить amount (≤ залишку групи) на документи й рядки. Повертає рознесену суму."""
    amount = round(min(amount, g.left), 2)
    if amount <= 0:
        return 0.0
    paid = paid_map(db, [d.id for d in g.docs])
    lefts = {d.id: max(doc_total(d) - paid.get(d.id, 0), 0) for d in g.docs}
    base = sum(lefts.values()) or 1
    done = 0.0
    docs = [d for d in g.docs if lefts[d.id] > 0]
    for i, d in enumerate(docs):
        part = round(amount - done, 2) if i == len(docs) - 1 else round(amount * lefts[d.id] / base, 2)
        lines = [ln for ln in d.lines if line_sum(ln) > 0]
        tot = sum(line_sum(ln) for ln in lines) or 1
        acc = 0.0
        for j, ln in enumerate(lines):
            la = round(part - acc, 2) if j == len(lines) - 1 else round(part * line_sum(ln) / tot, 2)
            db.add(PaymentAlloc(txn_id=txn.id if txn else None, doc_id=d.id, line_id=ln.id, amount=la, fop=fop, by_user=user_id))
            acc += la
        if not lines:
            db.add(PaymentAlloc(txn_id=txn.id if txn else None, doc_id=d.id, amount=part, fop=fop, by_user=user_id))
        if fop and not d.paid_by:
            d.paid_by = fop
        done += part
    db.flush()
    if txn and done > 0:
        _book_txn(db, txn, done, g)
    return round(done, 2)


def _book_txn(db: Session, txn: BankTxn, amount: float, g) -> None:
    """Оплата поставки з виписки monobank → фіноперація «Закупка товара» з рахунку CRM, привʼязаного до рахунку monobank."""
    from ..integrations import monobank
    from ..models import FinOp
    box = monobank.cashbox_for(db, txn.account, txn.fop)
    if not box:
        return
    nums = ", ".join(d.number for d in g.docs if getattr(d, "number", None))[:200]
    # цей самий платіж уже записано витратою з платіжного календаря (той самий рахунок, сума, ±3 дні) — другу витрату не створюємо
    from datetime import timedelta as _td
    mark = f"[bank:{txn.id}]"
    day = txn.at.date()
    stornoed = {x for (x,) in db.execute(select(FinOp.storno_of).where(FinOp.storno_of.is_not(None), FinOp.deleted_at.is_(None)))}
    for x in db.scalars(select(FinOp).where(FinOp.kind == "expense", FinOp.cashbox == box, FinOp.deleted_at.is_(None), FinOp.storno_of.is_(None),
                                            FinOp.ref.like("paycal:%"), FinOp.day >= day - _td(days=3), FinOp.day <= day + _td(days=3))
                        .order_by(FinOp.id)):
        if abs((x.amount or 0) - amount) > 0.005 or x.id in stornoed:
            continue
        c = x.comment or ""
        if "[bank:" in c and mark not in c:
            continue                                  # ця витрата вже привʼязана до іншого списання (два замовлення на однакову суму)
        if mark not in c:
            x.comment = (c + f" · поставка {nums} {mark}")[:500]
        db.flush()
        return
    db.add(FinOp(day=txn.at.date(), kind="expense", category="Закупка товара", amount=round(amount, 2), cashbox=box,
                 counterparty=(g.docs[0].supplier if g.docs else None) or txn.counter_name, ref=f"banktxn:{txn.id}",
                 comment=f"Оплата поставки {nums} · monobank ФОП {txn.fop or ''}"[:500]))
    db.flush()


def revert_booked_without_supply(db: Session) -> int:
    """Скасувати списання оплат «без поставки»: платіж знову чекає на поставку, різниця з банком видна у «Стан рахунків»."""
    from ..models import FinOp
    n = 0
    for t in db.scalars(select(BankTxn).where(BankTxn.status == "booked")).all():
        for op in db.scalars(select(FinOp).where(FinOp.ref == f"banktxn:{t.id}", FinOp.deleted_at.is_(None))):
            op.deleted_at = datetime.utcnow()
            n += 1
        t.status, t.note = "new", None
    db.commit()
    return n


def backfill_finops(db: Session) -> int:
    """Оплати поставок monobank, рознесені раніше, — у журнал фіноперацій (якщо ще не там). Повертає к-сть створених."""
    from ..models import FinOp
    have = {r for (r,) in db.execute(select(FinOp.ref).where(FinOp.ref.like("banktxn:%"), FinOp.deleted_at.is_(None)))}
    sums: dict = {}
    for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.txn_id.is_not(None))):
        x = sums.setdefault(a.txn_id, {"amount": 0.0, "docs": set()})
        x["amount"] += a.amount or 0
        x["docs"].add(a.doc_id)
    n = 0
    for tid, x in sums.items():
        if f"banktxn:{tid}" in have or x["amount"] <= 0:
            continue
        txn = db.get(BankTxn, tid)
        if not txn:
            continue
        docs = [d for d in (db.get(StockDoc, i) for i in sorted(x["docs"])) if d]
        _book_txn(db, txn, round(x["amount"], 2), type("G", (), {"docs": docs})())
        n += 1
    db.commit()
    return n


def unallocate_txn(db: Session, txn: BankTxn) -> None:
    from ..models import FinOp
    for op in db.scalars(select(FinOp).where(FinOp.ref == f"banktxn:{txn.id}", FinOp.deleted_at.is_(None))):
        op.deleted_at = datetime.utcnow()             # оплату знято з поставки / з журналу — фіноперацію прибираємо
    docs = set()
    for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.txn_id == txn.id)):
        docs.add(a.doc_id)
        db.delete(a)
    txn.status, txn.note = "new", None
    db.flush()
    for did in docs:                                # «яким ФОП оплачено» — за тими оплатами, що лишились
        d = db.get(StockDoc, did)
        if d:
            left = db.scalars(select(PaymentAlloc.fop).where(PaymentAlloc.doc_id == did, PaymentAlloc.fop.is_not(None))).first()
            d.paid_by = left
    db.commit()


def clear_manual(db: Session, g: Group) -> None:
    from ..models import FinOp
    for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.doc_id.in_([d.id for d in g.docs]),
                                                   PaymentAlloc.txn_id.is_(None))):
        db.delete(a)
    for x in db.scalars(select(FinOp).where(FinOp.ref.in_([f"stockpay:{d.id}" for d in g.docs]), FinOp.deleted_at.is_(None))):
        x.deleted_at = datetime.utcnow()                    # готівку, списану з каси за цю накладну, — повертаємо
    db.commit()


# ---------------- оплата поставки готівкою з каси ----------------
CASH_PREFIX = "Готівка · "


def cash_boxes(db: Session) -> list[str]:
    """Каси з готівкою (тип «Готівка»), з яких можна оплатити поставку."""
    from . import cashboxes as cb
    return [x["name"] for x in cb.items(db) if not x.get("deleted") and x.get("active", True) and x.get("type") == "cash"]


def other_boxes(db: Session) -> list[str]:
    """Термінали й інші каси (не monobank-рахунки): оплату постачальнику з них теж списуємо витратою з цієї каси."""
    from . import cashboxes as cb
    return [x["name"] for x in cb.items(db) if not x.get("deleted") and x.get("active", True) and x.get("type") in ("card", "other")]


def supply_articles(db: Session) -> list[str]:
    """Статті витрат для оплати поставки: спершу «закуп…»."""
    from . import fin_articles as fa
    xs = fa.names(db, "expense")
    return sorted(xs, key=lambda n: (0 if "закуп" in n.lower() else 1, n.lower()))


def cash_expense(db: Session, g: Group, amount: float, fop: str | None, user_id: int | None = None,
                 category: str | None = None):
    """fop = «Готівка · <каса>» → витрата у «Фіноперації» з цієї каси (залишок каси зменшується). Повертає FinOp або None."""
    from datetime import date as _date
    from ..models import FinOp
    if not fop or not fop.startswith(CASH_PREFIX) or not amount or amount <= 0 or not g.docs:
        return None
    box = fop[len(CASH_PREFIX):].strip()
    arts = supply_articles(db)
    cat = category if category in arts else (arts[0] if arts else "Закупівля товару")
    d0 = g.docs[0]
    x = FinOp(day=_date.today(), kind="expense", category=cat[:60], amount=round(amount, 2), cashbox=box[:100],
              counterparty=(g.supplier or "")[:200] or None, ref=f"stockpay:{d0.id}", created_by=user_id,
              comment=f"Оплата поставки з каси «{box}» · накладна {g.ext_no or ('№' + str(d0.id))}"[:500])
    db.add(x)
    db.commit()
    return x


# ---------------- автоматичне зіставлення ----------------

def _iban(v: str | None) -> str:
    return re.sub(r"\s", "", (v or "")).upper()


# слова організаційно-правової форми — за ними постачальника не впізнаємо («ТОВАРИСТВО З ОБМЕЖЕНОЮ…» є в усіх ТОВ)
LEGAL_WORDS = {"тов", "фоп", "пп", "тзов", "ооо", "llc", "ltd", "ат", "пат", "прат", "кп", "дп", "товариство", "обмеженою",
               "відповідальністю", "відповідальн", "фізична", "особа", "підприємець", "приватне", "підприємство", "акціонерне",
               "публічне", "приватне", "компанія", "company", "група", "україна", "україни", "ukraine", "з", "та", "і", "и"}


def name_words(v: str | None) -> set[str]:
    """Значущі слова назви: без форми власності, регістр і латинська/кирилична «т» зведені."""
    words = norm(v or "").lower().replace("t", "т").split()
    return {w for w in words if len(w) >= 3 and w not in LEGAL_WORDS and not w.isdigit()}


def supplier_match(db: Session, txn: BankTxn) -> tuple[Supplier | None, str]:
    """(постачальник, як упізнано): 'req' — за IBAN / ЄДРПОУ (надійно), 'name' — лише за назвою отримувача."""
    from .suppliers import find
    from ..models import SupplierEntity
    hit = find(db, txn.counter_iban, txn.counter_edrpou)           # IBAN / ЄДРПОУ будь-якої юр. особи постачальника
    if hit:
        return hit[0], "req"
    words = name_words(txn.counter_name)
    if not words:
        return None, ""
    sups = db.scalars(select(Supplier)).all()
    ent_names: dict[int, set] = {}
    for e in db.scalars(select(SupplierEntity)):
        ent_names.setdefault(e.supplier_id, set()).update(name_words(e.legal_name))
    hits = [x for x in sups if words & (name_words(x.legal_name) | name_words(x.name) | ent_names.get(x.id, set()))]
    return (hits[0], "name") if len(hits) == 1 else (None, "")


def supplier_for(db: Session, txn: BankTxn) -> Supplier | None:
    return supplier_match(db, txn)[0]


def _digits_in(text: str | None) -> set[str]:
    return set(re.findall(r"\d{3,}", text or ""))


def match_txn(db: Session, txn: BankTxn) -> str:
    """Розносить платіж, якщо збіг однозначний. Повертає статус."""
    if txn.amount >= 0 or txn.status in ("matched", "ignored"):
        return txn.status
    sup, how = supplier_match(db, txn)
    if txn.supplier_id and (not sup or sup.id != txn.supplier_id):
        sup, how = db.get(Supplier, txn.supplier_id), "name"     # вибрано раніше — без реквізитів, лише обережно
    if not sup:
        return txn.status
    if how == "req":
        txn.supplier_id = sup.id
    already = float(db.scalar(select(func.sum(PaymentAlloc.amount)).where(PaymentAlloc.txn_id == txn.id)) or 0)
    amt = round(-txn.amount - already, 2)          # частково рознесений платіж — доносимо залишок
    if amt <= TOL:
        txn.status = "matched"
        db.commit()
        return txn.status
    day = txn.at.date() if txn.at else None
    rej = rejected_keys(txn)
    open_g = [g for g in groups(db, sup.name, only_open=True) if g.key not in rej and in_window(day, g.date)]
    open_g.sort(key=lambda g: (g.date or day or datetime.min.date()))    # старші накладні — першими
    nums = _digits_in(txn.description)
    by_no = [g for g in open_g if g.ext_no and (set(re.findall(r"\d{3,}", g.ext_no)) & nums)]
    by_amt = [g for g in open_g if abs(g.left - amt) <= TOL]
    target = by_no[0] if len(by_no) == 1 else (by_amt[0] if len(by_amt) == 1 else None)
    if already > TOL:                              # спершу — та сама накладна, на яку платіж уже частково ліг
        prev = {a.doc_id for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.txn_id == txn.id))}
        same = [g for g in open_g if any(d.id in prev for d in g.docs)]
        if same:
            target = same[0]
    if not target and how == "req" and len(open_g) == 1 and open_g[0].left + TOL >= amt:
        target = open_g[0]                         # єдина відкрита накладна — лише якщо постачальника впізнано за реквізитами
    if target and how == "name" and not by_no and not already:
        target = None                              # лише за назвою + сума — не розносимо сами, чекає ручного рішення
    if not target:
        db.commit()
        return txn.status
    done = allocate(db, target, amt, txn=txn, fop=txn.fop)
    txn.status = "matched" if done >= amt - TOL else "partial"
    txn.note = f"→ {target.label}"
    db.commit()
    return txn.status


def out_of_window(db: Session, txn: BankTxn) -> bool:
    """Платіж рознесено на накладну поза часовим вікном (напр. старий платіж на нову накладну)."""
    day = txn.at.date() if txn.at else None
    for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.txn_id == txn.id)):
        d = db.get(StockDoc, a.doc_id)
        if d and not in_window(day, d.doc_date):
            return True
    return False


def weak_auto(db: Session) -> list[BankTxn]:
    """Сумнівні автоматичні рознесення: постачальника впізнано не за IBAN / ЄДРПОУ або дата платежу поза вікном накладної."""
    tids = {a.txn_id for a in db.scalars(select(PaymentAlloc).where(PaymentAlloc.txn_id.is_not(None), PaymentAlloc.by_user.is_(None)))}
    out = []
    for tid in tids:
        t = db.get(BankTxn, tid)
        if t and (supplier_match(db, t)[1] != "req" or out_of_window(db, t)):
            out.append(t)
    return out


def learn_entity(db: Session, txn: BankTxn, sup: Supplier) -> bool:
    """Платіж рознесли на постачальника вручну — запамʼятати реквізити отримувача як його юр. особу."""
    from .suppliers import find, save_entity
    if not (txn.counter_iban or txn.counter_edrpou):
        return False
    hit = find(db, txn.counter_iban, txn.counter_edrpou)
    if hit and hit[1]:
        return False
    try:
        save_entity(db, sup, {"legal_name": (txn.counter_name or "")[:300], "iban": txn.counter_iban or "",
                              "edrpou": txn.counter_edrpou or "", "note": "з платежу monobank"})
        return True
    except ValueError:
        db.rollback()
        return False


def rematch_all(db: Session) -> int:
    n = 0
    for t in db.scalars(select(BankTxn).where(BankTxn.status.in_(("new", "partial")), BankTxn.amount < 0)).all():
        if match_txn(db, t) in ("matched", "partial"):
            n += 1
    return n


def by_product(db: Session, doc_ids: list[int]) -> dict[int, float]:
    """Оплачено по рядках (line_id → ₴) — для показу «що саме оплачено»."""
    out = defaultdict(float)
    for lid, s in db.execute(select(PaymentAlloc.line_id, func.sum(PaymentAlloc.amount))
                             .where(PaymentAlloc.doc_id.in_(doc_ids or [0]), PaymentAlloc.line_id.is_not(None))
                             .group_by(PaymentAlloc.line_id)):
        out[lid] = float(s or 0)
    return out
