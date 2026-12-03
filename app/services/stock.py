"""Складський облік у CRM: журнал рухів, документи, залишки, автосписання продажів і процедур.

Правда по складу — журнал StockMove (залишок = сума рухів по товару і складу).
Облік стартує документом «Стартові залишки» (з поточних залишків CleverBox / імпорту Excel);
після старту продажі з CleverBox списують вітрину, а надані послуги — матеріали за нормами.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from ..models import (Product, StockLevel, StockDoc, StockDocLine, StockMove, ProductPurchase, ProductSale, Visit,
                      ProcedureNorm, SyncState, Supplier, SupplierInvoice)
from .catalog import WAREHOUSES

DOC_KINDS = {"supply": "Поставка", "order": "Замовлення", "transfer": "Переміщення", "writeoff": "Списання",
             "return": "Повернення", "inventory": "Інвентаризація", "opening": "Стартові залишки"}
DOC_PREFIX = {"supply": "П", "order": "З", "transfer": "ПМ", "writeoff": "С", "return": "В", "inventory": "І", "opening": "СТ"}
WRITEOFF_REASONS = ["Використано в кабінеті", "Прострочено", "Пошкоджено", "Брак", "Подарунок / тестер", "Інше"]
MOVE_KINDS = {"supply": "Поставка", "sale": "Продаж", "procedure": "Процедура", "writeoff": "Списання",
              "transfer": "Переміщення", "return": "Повернення", "inventory": "Інвентаризація", "opening": "Старт",
              "batch": "Терміни"}
STATUS = {"draft": "Чернетка", "posted": "Проведено", "cancelled": "Скасовано", "sent": "Відправлено",
          "received": "Отримано"}


class StockError(Exception):
    pass


# ---------------- старт обліку ----------------

def ledger_start(db: Session) -> datetime | None:
    st = db.get(SyncState, "stock_ledger_start")
    return datetime.fromisoformat(st.value) if st and st.value else None


def ledger_active(db: Session) -> bool:
    return ledger_start(db) is not None


def start_ledger(db: Session, user_id: int | None = None, snapshot: dict | None = None) -> StockDoc:
    """Документ «Стартові залишки» з поточних залишків (CleverBox / Excel) і дата старту обліку.
    snapshot — знімок звіту «Залишки по складах» (catalog.parse_balances): тоді окремий документ на кожен склад."""
    if ledger_active(db):
        raise StockError("Облік уже розпочато")
    if snapshot:
        return _start_from_snapshot(db, user_id, snapshot)
    products = db.scalars(select(Product)).all()
    by_cb = {p.cb_product_id: p for p in products if p.cb_product_id}
    qty: dict[int, float] = defaultdict(float)
    for lv in db.scalars(select(StockLevel)):
        p = by_cb.get(lv.cb_product_id)
        if p and lv.qty and lv.qty > 0:
            qty[p.id] += lv.qty
    doc = new_doc(db, "opening", user_id=user_id, note="Залишки на момент старту обліку в CRM")
    pmap = {p.id: p for p in products}
    for pid, q in qty.items():
        doc.lines.append(StockDocLine(product_id=pid, qty=q, unit_cost=pmap[pid].cost))
    db.flush()
    now = datetime.now()
    for ln in doc.lines:
        p = pmap[ln.product_id]
        db.add(StockMove(product_id=p.id, warehouse=p.warehouse or "vitrina", qty=ln.qty, kind="opening", at=now,
                         doc_id=doc.id, unit_cost=ln.unit_cost))
    doc.status, doc.posted_at = "posted", now
    st = db.get(SyncState, "stock_ledger_start") or SyncState(key="stock_ledger_start")
    st.value = now.isoformat(timespec="seconds")
    db.merge(st)
    db.commit()
    return doc


def _start_from_snapshot(db: Session, user_id: int | None, snap: dict) -> StockDoc:
    now = datetime.now()
    per_wh: dict[str, list] = defaultdict(list)
    for pid, wh, q, cost in snap.get("items", []):
        if q and q > 0 and db.get(Product, pid):
            per_wh[wh].append((pid, q, round(cost / q, 4) if cost else None))
    if not per_wh:
        raise StockError("У файлі немає додатних залишків")
    first = None
    for wh in [w for w in WAREHOUSES if w in per_wh]:
        doc = new_doc(db, "opening", user_id=user_id, wh_to=wh,
                      note=f"Залишки зі звіту CleverBox «Залишки по складах» на {snap.get('date', '')}")
        for pid, q, c in per_wh[wh]:
            doc.lines.append(StockDocLine(product_id=pid, qty=q, unit_cost=c))
        db.flush()
        for ln in doc.lines:
            db.add(StockMove(product_id=ln.product_id, warehouse=wh, qty=ln.qty, kind="opening", at=now,
                             doc_id=doc.id, unit_cost=ln.unit_cost))
        doc.status, doc.posted_at = "posted", now
        first = first or doc
    st = db.get(SyncState, "stock_ledger_start") or SyncState(key="stock_ledger_start")
    st.value = now.isoformat(timespec="seconds")
    db.merge(st)
    db.commit()
    return first


def reconcile_from_snapshot(db: Session, snap: dict, user_id: int | None = None, as_of: date | None = None) -> list[StockDoc]:
    """Облік уже ведеться: чернетки інвентаризацій по складах — факт = залишок CleverBox (від'ємне → 0),
    облікова к-сть — з журналу CRM. Товари, яких немає у файлі, але є в CRM, — з фактом 0.
    Нічого не проводиться: власник переглядає різницю і проводить сам."""
    if not ledger_active(db):
        raise StockError("Облік ще не розпочато — почніть його з цього файлу")
    bal = balances(db)
    # as_of: звірка на кінець дня (напр. 31.10 — останній день CleverBox): різниця = залишок CleverBox − залишок CRM на той момент;
    # рухи після цієї дати (тестові чеки тощо) не впливають. Документ — тією датою.
    ref = balances(db, at=datetime.combine(as_of, datetime.max.time())) if as_of else bal
    fact: dict[str, dict[int, float]] = defaultdict(dict)
    for pid, wh, q, _ in snap.get("items", []):
        if db.get(Product, pid):
            fact[wh][pid] = fact[wh].get(pid, 0.0) + max(q or 0.0, 0.0)
    for (pid, wh), q in ref.items():
        if q and pid not in fact[wh]:
            fact[wh][pid] = 0.0
    docs = []
    for wh in [w for w in WAREHOUSES if fact.get(w)]:
        kw = {"doc_date": as_of} if as_of else {}
        doc = new_doc(db, "inventory", user_id=user_id, wh_from=wh,
                      note=f"Звірка з CleverBox «Залишки по складах» на {as_of.strftime('%d.%m.%Y') if as_of else snap.get('date', '')}"
                           + (" (кінець дня; рухи після цієї дати не враховано)" if as_of else ""), **kw)
        for pid, q in sorted(fact[wh].items()):
            diff = round(q - ref.get((pid, wh), 0.0), 4)
            if as_of and abs(diff) < 1e-6:
                continue
            # проведення рахує різницю від поточного залишку → факт підставляємо так, щоб різниця була саме diff
            doc.lines.append(StockDocLine(product_id=pid, qty=round(bal.get((pid, wh), 0.0) + diff, 4) if as_of else q,
                                          sys_qty=bal.get((pid, wh), 0.0)))
        if as_of and not doc.lines:
            db.delete(doc)
            continue
        docs.append(doc)
    db.commit()
    return docs


# ---------------- документи ----------------

def next_number(db: Session, kind: str) -> str:
    n = db.scalar(select(func.count()).select_from(StockDoc).where(StockDoc.kind == kind)) or 0
    return f"{DOC_PREFIX.get(kind, 'Д')}-{n + 1:04d}"


def new_doc(db: Session, kind: str, user_id: int | None = None, **kw) -> StockDoc:
    if kind not in DOC_KINDS:
        raise StockError("Невідомий тип документа")
    doc = StockDoc(kind=kind, number=next_number(db, kind), doc_date=kw.pop("doc_date", None) or date.today(),
                   status="draft", created_by=user_id, **kw)
    if kind == "supply" and not doc.wh_to:
        doc.wh_to = "vitrina"
    db.add(doc)
    db.flush()
    return doc


def balances(db: Session, warehouse: str | None = None, at: datetime | None = None) -> dict[tuple[int, str], float]:
    q = select(StockMove.product_id, StockMove.warehouse, func.sum(StockMove.qty)).group_by(StockMove.product_id,
                                                                                         StockMove.warehouse)
    if warehouse:
        q = q.where(StockMove.warehouse == warehouse)
    if at:
        q = q.where(StockMove.at <= at)
    return {(pid, wh): float(s or 0) for pid, wh, s in db.execute(q)}


def balance_by_product(db: Session) -> dict[int, float]:
    out: dict[int, float] = defaultdict(float)
    for (pid, _wh), q in balances(db).items():
        out[pid] += q
    return out


# ---------------- партії (термін придатності) ----------------

def batch_balances(db: Session, product_id: int | None = None, warehouse: str | None = None) -> dict[tuple, float]:
    """{(товар, склад, термін): к-сть}. Термін None — партія без терміну (стартові залишки, старі рухи)."""
    q = select(StockMove.product_id, StockMove.warehouse, StockMove.expiry_date, func.sum(StockMove.qty)) \
        .group_by(StockMove.product_id, StockMove.warehouse, StockMove.expiry_date)
    if product_id:
        q = q.where(StockMove.product_id == product_id)
    if warehouse:
        q = q.where(StockMove.warehouse == warehouse)
    return {(p, w, e): float(s or 0) for p, w, e, s in db.execute(q)}


def _fefo(cache: dict, db: Session, pid: int, wh: str, qty: float) -> list[tuple]:
    """Розкласти списання qty (>0) по партіях: спершу без терміну (найстаріші залишки), далі — найближчий термін.
    cache — залишки партій у межах однієї операції (щоб кілька рядків не списали одну партію двічі)."""
    key = (pid, wh)
    if key not in cache:
        cache[key] = {e: q for (p, w, e), q in batch_balances(db, pid, wh).items()}
    left, out = qty, []
    for e in sorted(cache[key], key=lambda e: (e is not None, e or date.min)):
        avail = cache[key][e]
        if avail <= 0 or left <= 0:
            continue
        take = min(avail, left)
        out.append((e, round(take, 4)))
        cache[key][e] = avail - take
        left = round(left - take, 4)
    if left > 0:                                    # бракує — у мінус останньої (найпізнішої) або «без терміну»
        e = max((e for e in cache[key] if e), default=None) if out else None
        out.append((e, left))
        cache[key][e] = cache[key].get(e, 0) - left
    return out


def _move(db, doc, ln, wh, qty, kind, note=None, cache=None):
    """Рух документа. Прихід — у партію терміну рядка; списання — з партії рядка або FEFO. Повертає розклад."""
    at = datetime.combine(doc.doc_date, datetime.now().time())
    parts = [(ln.expiry_date, qty)] if qty > 0 or ln.expiry_date else \
        [(e, -q) for e, q in _fefo(cache if cache is not None else {}, db, ln.product_id, wh, -qty)]
    for e, q in parts:
        db.add(StockMove(product_id=ln.product_id, warehouse=wh, qty=q, kind=kind, at=at, doc_id=doc.id,
                         unit_cost=ln.unit_cost, note=note, patient_id=doc.patient_id, expiry_date=e))
    return parts


def duplicate_of(db: Session, doc: StockDoc) -> StockDoc | None:
    """Та сама поставка вже проведена: той самий постачальник і № накладної, ті самі товари й кількості."""
    if doc.kind != "supply" or not (doc.ext_no or "").strip():
        return None
    mine = sorted((ln.product_id, round(float(ln.qty or 0), 3)) for ln in doc.lines if ln.qty)
    if not mine:
        return None
    for d in db.scalars(select(StockDoc).where(StockDoc.kind == "supply", StockDoc.status == "posted", StockDoc.id != doc.id,
                                               StockDoc.ext_no == doc.ext_no)):
        if (d.supplier or "").strip().lower() != (doc.supplier or "").strip().lower():
            continue
        if sorted((ln.product_id, round(float(ln.qty or 0), 3)) for ln in d.lines if ln.qty) == mine:
            return d
    return None


def post(db: Session, doc: StockDoc, allow_negative: bool = True, force: bool = False) -> None:
    """Провести документ: створити рухи. Поставка також створює закупівлі (сер./остання ціна, термін)."""
    if doc.status not in ("draft", "sent"):
        raise StockError("Документ уже проведено або скасовано")
    dup = None if force else duplicate_of(db, doc)
    if dup:
        raise StockError(f"Схоже на дубль: така сама поставка за накладною №{doc.ext_no} вже проведена — {dup.number}. "
                         "Якщо це справді окрема поставка, поставте галочку «Це не дубль» і проведіть ще раз")
    if doc.kind == "order":
        raise StockError("Замовлення не проводиться — прийміть його як поставку")
    lines = [ln for ln in doc.lines if ln.qty or doc.kind == "inventory"]
    if not lines:
        raise StockError("Додайте хоча б один товар")
    k = doc.kind
    if k in ("supply", "transfer") and not doc.wh_to:
        raise StockError("Оберіть склад отримання")
    if k in ("transfer", "writeoff", "inventory") and not doc.wh_from:
        raise StockError("Оберіть склад")
    if k == "transfer" and doc.wh_from == doc.wh_to:
        raise StockError("Склади відправлення і отримання однакові")
    if k == "return" and not (doc.wh_from or doc.wh_to):
        raise StockError("Оберіть склад")
    bal = balances(db)
    cache: dict = {}
    if k == "inventory":
        for ln in lines:
            sys_q = bal.get((ln.product_id, doc.wh_from), 0.0)
            ln.sys_qty = sys_q
            diff = round((ln.qty or 0) - sys_q, 4)
            if diff:
                _move(db, doc, ln, doc.wh_from, diff, "inventory", "надлишок" if diff > 0 else "нестача", cache)
    else:
        for ln in lines:
            q = abs(ln.qty)
            if k == "supply":
                _move(db, doc, ln, doc.wh_to, q, "supply")
                db.add(ProductPurchase(product_id=ln.product_id, bought_on=doc.doc_date, qty=q, unit_cost=ln.unit_cost or 0,
                                       supplier=doc.supplier, expiry_date=ln.expiry_date, doc_no=doc.ext_no or doc.number,
                                       note=f"stockdoc:{doc.id}"))
                if doc.supplier:
                    p = db.get(Product, ln.product_id)
                    p.supplier = p.supplier or doc.supplier
            elif k == "transfer":
                parts = _move(db, doc, ln, doc.wh_from, -q, "transfer", f"→ {WAREHOUSES.get(doc.wh_to)}", cache)
                for e, pq in parts:                  # на склад отримання — ті самі партії
                    db.add(StockMove(product_id=ln.product_id, warehouse=doc.wh_to, qty=-pq, kind="transfer",
                                     at=datetime.combine(doc.doc_date, datetime.now().time()), doc_id=doc.id,
                                     unit_cost=ln.unit_cost, note=f"← {WAREHOUSES.get(doc.wh_from)}", expiry_date=e))
            elif k == "writeoff":
                _move(db, doc, ln, doc.wh_from, -q, "writeoff", doc.reason, cache)
            elif k == "return":
                if doc.reason == "patient":                  # пацієнт повернув — товар назад на склад
                    _move(db, doc, ln, doc.wh_to or doc.wh_from, q, "return", "від пацієнта")
                else:                                        # повернення постачальнику
                    _move(db, doc, ln, doc.wh_from or doc.wh_to, -q, "return", "постачальнику", cache)
            if not allow_negative and k in ("transfer", "writeoff") and bal.get((ln.product_id, doc.wh_from), 0) < q:
                raise StockError(f"Недостатньо залишку: {ln.product.name}")
    doc.status, doc.posted_at = "posted", datetime.now()
    if k == "return":                                        # повернення постачальнику під реалізацію → мінус з «На реалізації»
        from . import consign as _cs
        _cs.apply_return(db, doc)
    db.commit()


def cancel(db: Session, doc: StockDoc) -> None:
    """Скасувати проведений документ: рухи видаляються, закупівлі з поставки теж."""
    if doc.kind == "opening":
        raise StockError("Стартові залишки не скасовуються — зробіть інвентаризацію")
    if doc.status == "posted":
        db.execute(StockMove.__table__.delete().where(StockMove.doc_id == doc.id))
        if doc.kind == "supply":
            db.execute(ProductPurchase.__table__.delete().where(ProductPurchase.note == f"stockdoc:{doc.id}"))
        if doc.kind == "return":
            from . import consign as _cs
            _cs.revert_return(db, doc)
    doc.status = "cancelled"
    db.commit()


def prev_costs(db: Session, pids: list[int], exclude_doc: int | None = None, until: date | None = None) -> dict[int, float]:
    """Попередня ціна закупівлі за одиницю обліку (остання закупівля до дати, без цього документа) — для контролю цін у поставці."""
    q = select(ProductPurchase).where(ProductPurchase.product_id.in_(list(pids) or [0]), ProductPurchase.unit_cost > 0)
    if exclude_doc:
        q = q.where((ProductPurchase.note.is_(None)) | (ProductPurchase.note != f"stockdoc:{exclude_doc}"))
    if until:
        q = q.where(ProductPurchase.bought_on <= until)
    out: dict[int, float] = {}
    for pp in db.scalars(q.order_by(ProductPurchase.bought_on, ProductPurchase.id)):
        out[pp.product_id] = float(pp.unit_cost)
    return out


def price_check(new: float | None, old: float | None) -> dict | None:
    """Порівняння ціни з попередньою: різниця, %, і «підозріло» — у 3+ рази більше чи менше (схоже на помилку одиниць)."""
    if not new or not old:
        return None
    d = round(new - old, 2)
    r = new / old
    return {"old": old, "diff": d, "pct": round(100 * d / old, 1), "x": round(r if r >= 1 else 1 / r, 1), "bad": r >= 3 or r <= 1 / 3}


def reopen(db: Session, doc: StockDoc) -> None:
    """Виправити проведений документ: рухи й закупівлі прибираються, документ знову чернетка (номер, файли, накладна лишаються).
    Документ з рознесеною оплатою не відкривається — спершу скасуйте рознесення."""
    from ..models import PaymentAlloc
    if doc.status != "posted" or doc.kind in ("opening", "order"):
        raise StockError("Повернути в чернетку можна лише проведений документ")
    if db.scalar(select(PaymentAlloc.id).where(PaymentAlloc.doc_id == doc.id).limit(1)):
        raise StockError("На документ рознесено оплату — спершу скасуйте рознесення платежу")
    cancel(db, doc)
    doc.status = "draft"
    db.commit()


def archive(db: Session, doc: StockDoc, user_id: int | None = None, note: str | None = None) -> None:
    """«Видалити» документ: проведений спершу скасовується (рухи прибираються), потім іде в архів.
    Документ із оплатою (рознесені платежі) не видаляється — спершу скасуйте рознесення."""
    from ..models import PaymentAlloc
    if doc.archived_at:
        return
    if doc.kind == "opening":
        raise StockError("Стартові залишки не видаляються — зробіть інвентаризацію")
    if db.scalar(select(PaymentAlloc.id).where(PaymentAlloc.doc_id == doc.id).limit(1)):
        raise StockError("На документ рознесено оплату — спершу скасуйте рознесення платежу")
    prev = doc.status
    if doc.status != "cancelled":
        cancel(db, doc)
    doc.archived_at, doc.archived_by, doc.archived_from = datetime.utcnow(), user_id, prev
    doc.archive_note = (note or "").strip()[:300] or None
    db.commit()


def restore(db: Session, doc: StockDoc) -> None:
    """З архіву: чернетка (проведений — знову чернеткою, провести ще раз) або скасований."""
    if not doc.archived_at:
        return
    doc.status = "cancelled" if doc.archived_from == "cancelled" else "draft"
    doc.archived_at = doc.archived_by = doc.archived_from = doc.archive_note = None
    db.commit()


def receive_order(db: Session, order: StockDoc, user_id: int | None = None) -> StockDoc:
    """Замовлення → чернетка поставки з тими самими товарами."""
    if order.kind != "order" or order.status in ("received", "cancelled"):
        raise StockError("Замовлення вже отримано або скасовано")
    sup = new_doc(db, "supply", user_id=user_id, supplier=order.supplier, wh_to=order.wh_to or "vitrina",
                  source_id=order.id, note=f"За замовленням {order.number}")
    for ln in order.lines:
        sup.lines.append(StockDocLine(product_id=ln.product_id, qty=ln.qty, unit_cost=ln.unit_cost))
    order.status = "received"
    db.commit()
    return sup


def inventory_prefill(db: Session, doc: StockDoc, brands: list[str] | None = None, only_stock: bool = False) -> int:
    """Інвентаризація: товари складу з обліковою к-стю (фактичну вводять поверх). brands — лише ці бренди; only_stock — лише з залишком."""
    bal = balances(db, doc.wh_from)
    have = {ln.product_id for ln in doc.lines}
    pids = {pid for (pid, _), q in bal.items() if q}
    if not only_stock:
        pids |= {p.id for p in db.scalars(select(Product).where(Product.warehouse == doc.wh_from, Product.active.is_not(False)))}
    if brands:
        bl = {b.strip().lower() for b in brands if b.strip()}
        pids = {p.id for p in db.scalars(select(Product).where(Product.id.in_(list(pids) or [0]))) if (p.brand or "").strip().lower() in bl}
    n = 0
    for pid in sorted(pids - have):
        q = bal.get((pid, doc.wh_from), 0.0)
        doc.lines.append(StockDocLine(product_id=pid, qty=q, sys_qty=q))
        n += 1
    db.commit()
    return n


def inventory_keep(db: Session, doc: StockDoc, brands: list[str] | None = None, drop_zero: bool = False) -> int:
    """Чернетка інвентаризації: прибрати рядки інших брендів і/або з нульовим обліковим залишком. → скільки прибрано."""
    bal = balances(db, doc.wh_from)
    bl = {b.strip().lower() for b in brands or [] if b.strip()}
    n = 0
    for ln in list(doc.lines):
        p = ln.product
        if (bl and (p.brand or "").strip().lower() not in bl) or (drop_zero and abs(bal.get((ln.product_id, doc.wh_from), 0.0)) < 1e-9):
            db.delete(ln)
            n += 1
    db.commit()
    db.refresh(doc)
    return n


def order_from_critical(db: Session, rows, supplier: str | None, user_id: int | None = None) -> StockDoc | None:
    """Замовлення постачальнику з критичних залишків: до мін. залишку + потреба 30 днів."""
    doc = None
    for r in rows:
        p = r.product
        sup = p.supplier or r.last_supplier
        if supplier and sup != supplier:
            continue
        need = suggested_qty(r)
        if need <= 0:
            continue
        if doc is None:
            doc = new_doc(db, "order", user_id=user_id, supplier=supplier, wh_to=p.warehouse or "vitrina")
        doc.lines.append(StockDocLine(product_id=p.id, qty=need, unit_cost=r.cost))
    db.commit()
    return doc


def suggested_qty(r) -> int:
    stock = r.stock or 0
    target = (r.product.min_stock or 0) + r.need_30 + (round(r.sold_90 / 3) if r.sold_90 else 0)
    return max(0, int(round(target - stock)))


def is_critical(r) -> bool:
    if r.stock is None:
        return False
    if r.product.min_stock:
        return r.stock <= r.product.min_stock
    return r.stock <= 0 and (r.sold_90 or r.prescribed)


# ---------------- автосписання ----------------

def auto_moves(db: Session) -> dict:
    """Після синку CleverBox: продажі списують товар (вітрина), надані послуги — матеріали за нормами.
    Лише події після старту обліку; кожна подія — один раз (ref)."""
    start = ledger_start(db)
    if not start:
        return {}
    rep = {"sales": 0, "procedures": 0}
    existing = {r for (r,) in db.execute(select(StockMove.ref).where(StockMove.ref.is_not(None),
                                                                       StockMove.at >= start - timedelta(days=1)))}
    by_cb = {p.cb_product_id: p for p in db.scalars(select(Product).where(Product.cb_product_id.is_not(None)))}
    cache: dict = {}
    for s in db.scalars(select(ProductSale).where(ProductSale.sold_at >= start).order_by(ProductSale.sold_at)):
        if (s.external_id or "").startswith("crm:"):      # продаж каси CRM — склад уже списано при продажу
            continue
        ref = f"sale:{s.external_id}"
        p = by_cb.get(s.product_id)
        if ref in existing or not p:
            continue
        wh = p.warehouse or "vitrina"
        for i, (e, q) in enumerate(_fefo(cache, db, p.id, wh, float(s.quantity or 1))):
            db.add(StockMove(product_id=p.id, warehouse=wh, qty=-q, kind="sale", at=s.sold_at,
                             ref=ref if i == 0 else f"{ref}#{i}", patient_id=s.patient_id, note="продаж CleverBox", expiry_date=e))
        existing.add(ref)
        rep["sales"] += 1
    norms: dict[int, list[ProcedureNorm]] = defaultdict(list)
    for n in db.scalars(select(ProcedureNorm)):
        norms[n.service_id].append(n)
    if norms:
        for v in db.scalars(select(Visit).where(Visit.source == "cb_service_sale", Visit.status == "done",
                                                Visit.starts_at >= start, Visit.service_id.in_(list(norms)))):
            for n in norms[v.service_id]:
                ref = f"proc:{v.id}:{n.id}"
                if ref in existing:
                    continue
                wh = n.warehouse or n.product.warehouse or "single"
                for i, (e, q) in enumerate(_fefo(cache, db, n.product_id, wh, float(n.qty or 0))):
                    db.add(StockMove(product_id=n.product_id, warehouse=wh, qty=-q, kind="procedure", at=v.starts_at,
                                     ref=ref if i == 0 else f"{ref}#{i}", patient_id=v.patient_id,
                                     note=(v.service_name or "")[:300], expiry_date=e))
                existing.add(ref)
                rep["procedures"] += 1
    db.commit()
    return rep


# ---------------- постачальники ----------------

def ensure_suppliers(db: Session) -> None:
    """Довідник постачальників з товарів і закупівель (без дублів)."""
    have = {s.name.lower() for s in db.scalars(select(Supplier))}
    names = {x for (x,) in db.execute(select(Product.supplier).where(Product.supplier.is_not(None)).distinct())}
    names |= {x for (x,) in db.execute(select(ProductPurchase.supplier).where(ProductPurchase.supplier.is_not(None)).distinct())}
    names |= {x for (x,) in db.execute(select(SupplierInvoice.supplier).where(SupplierInvoice.supplier.is_not(None)).distinct())}
    for nm in sorted(names):
        if nm and nm.strip().lower() not in have:
            db.add(Supplier(name=nm.strip()[:200]))
            have.add(nm.strip().lower())
    db.commit()


@dataclass
class DocRow:
    doc: StockDoc
    items: int = 0
    qty: float = 0
    total: float = 0
    paid: float = 0
    author: str | None = None
    modes: dict | None = None
    legal: list | None = None          # юр. назви: з оплат (отримувач платежу) або основна юр. особа постачальника

    @property
    def pay_state(self) -> str:
        from .payments import pay_state
        return pay_state(self.total, self.paid)


def _line_cost(ln) -> float:
    """Ціна рядка за одиницю обліку: з документа, інакше — собівартість товару (за упаковку ÷ коефіцієнт)."""
    if ln.unit_cost:
        return float(ln.unit_cost)
    p = ln.product
    if not p or not p.cost:
        return 0.0
    k = p.coef if p.coef and p.coef > 0 else 1
    return float(p.cost) / k


def doc_rows(db: Session, kind: str, limit: int = 200, archived: bool = False) -> list[DocRow]:
    from ..models import User
    from .payments import paid_map
    q = select(StockDoc).where(StockDoc.kind == kind,
                               StockDoc.archived_at.is_not(None) if archived else StockDoc.archived_at.is_(None))
    docs = db.scalars(q.order_by(StockDoc.doc_date.desc(), StockDoc.id.desc()).limit(limit)).all()
    paid = paid_map(db, [d.id for d in docs]) if kind == "supply" else {}
    from .payments import modes_map
    modes = modes_map(db, [d.id for d in docs]) if kind == "supply" else {}
    names = {u.id: u.name for u in db.scalars(select(User))}
    legal: dict[int, list] = {}
    if kind in ("supply", "order", "return"):
        from ..models import BankTxn, PaymentAlloc, SupplierEntity
        ids = [d.id for d in docs]
        for did, cn in db.execute(select(PaymentAlloc.doc_id, BankTxn.counter_name).join(BankTxn, BankTxn.id == PaymentAlloc.txn_id)
                                  .where(PaymentAlloc.doc_id.in_(ids or [0])).distinct()):
            if cn and cn not in legal.setdefault(did, []):
                legal[did].append(cn)
        main = {s.name.lower(): e.legal_name for s, e in db.execute(
            select(Supplier, SupplierEntity).join(SupplierEntity, SupplierEntity.supplier_id == Supplier.id)
            .where(SupplierEntity.is_main.is_(True)))}
        for d in docs:
            if not legal.get(d.id) and d.supplier and main.get(d.supplier.lower()):
                legal[d.id] = [main[d.supplier.lower()]]
    out = []
    for d in docs:
        out.append(DocRow(d, len(d.lines), sum(abs(ln.qty or 0) for ln in d.lines),
                          round(sum(abs(ln.qty or 0) * _line_cost(ln) for ln in d.lines), 2),
                          round(paid.get(d.id, 0), 2), names.get(d.created_by) if d.created_by else None, modes.get(d.id) or {},
                          legal.get(d.id) or []))
    return out


def product_moves(db: Session, product_id: int, limit: int = 100):
    return db.scalars(select(StockMove).where(StockMove.product_id == product_id)
                      .order_by(StockMove.at.desc(), StockMove.id.desc()).limit(limit)).all()


# ---------------- поставки CleverBox (шапки) → оборот і борг постачальникам ----------------

def import_supplier_invoices(db: Session, path: str) -> dict:
    """Excel «Склад → Поставки» з CleverBox: Дата, time, N, статус, тип, постачальник, склад, Сума, оплата, Автор, Коментар.
    Оновлює за №; рядки без постачальника (інвентаризаційні надлишки) пропускає."""
    from .catalog import read_table, warehouse_of, _cell_num
    data = read_table(path)
    if not data or "n" not in data[0] or "постачальник" not in data[0]:
        return {"error": "Це не вивантаження «Поставки» з CleverBox (немає колонок N / постачальник)"}
    have = {x.cb_number: x for x in db.scalars(select(SupplierInvoice))}
    rep = {"rows": 0, "created": 0, "updated": 0, "skipped": 0}
    for r in data:
        num = str(r.get("n") or "").strip().removesuffix(".0")
        sup = str(r.get("постачальник") or "").strip()
        if not num:
            continue
        rep["rows"] += 1
        if sup in ("", "-"):
            rep["skipped"] += 1
            continue
        try:
            dt = datetime.strptime(f"{str(r.get('дата') or '').strip()} {str(r.get('time') or '00:00').strip()}", "%d.%m.%Y %H:%M")
        except ValueError:
            rep["skipped"] += 1
            continue
        x = have.get(num)
        if not x:
            x = SupplierInvoice(cb_number=num)
            db.add(x)
            have[num] = x
            rep["created"] += 1
        else:
            rep["updated"] += 1
        wname = str(r.get("склад") or "").strip()
        x.inv_date, x.supplier, x.warehouse_name, x.warehouse = dt, sup[:200], wname[:200] or None, warehouse_of(wname)
        x.amount = _cell_num(r.get("сума")) or 0.0
        if not x.paid_note:                       # оплату, відмічену в CRM, імпорт не затирає
            x.paid = _cell_num(r.get("оплата")) or 0.0
        x.status = str(r.get("статус") or "").strip()[:40] or None
        x.author = str(r.get("автор") or "").strip()[:200] or None
        x.comment = str(r.get("коментар") or "").strip()[:500] or None
    db.commit()
    ensure_suppliers(db)
    return rep


def supplier_stats(db: Session, d_from: datetime | None = None) -> dict[str, dict]:
    """Оборот за період, борг (за весь час), остання поставка, склади — по постачальниках (ключ — назва в нижньому регістрі)."""
    out: dict[str, dict] = defaultdict(lambda: {"turnover": 0.0, "n": 0, "debt": 0.0, "debt_n": 0, "last": None,
                                                "wh": defaultdict(float)})
    for x in db.scalars(select(SupplierInvoice).where(SupplierInvoice.status != "Чернетка")):
        a = out[(x.supplier or "").lower()]
        if x.debt > 1:
            a["debt"] += x.debt
            a["debt_n"] += 1
        a["last"] = max(filter(None, [a["last"], x.inv_date]))
        if d_from is None or x.inv_date >= d_from:
            a["turnover"] += x.amount or 0
            a["n"] += 1
            a["wh"][x.warehouse or "other"] += x.amount or 0
    return out


def batches_view(db: Session, product_id: int) -> list[dict]:
    """Партії товару на складах: склад, термін, к-сть, днів до кінця."""
    today = date.today()
    out = []
    for (p, w, e), q in batch_balances(db, product_id).items():
        if abs(q) < 1e-6:
            continue
        out.append({"wh": w, "expiry": e, "qty": round(q, 3), "days": (e - today).days if e else None})
    return sorted(out, key=lambda x: (x["wh"], x["expiry"] is None, x["expiry"] or date.max))


def reassign_batch(db: Session, move_id: int, expiry: date | None) -> StockMove | None:
    """Вибрати, з якого терміну продали / списали (для автоматичних продажів CleverBox і процедур)."""
    m = db.get(StockMove, move_id)
    if not m or m.qty >= 0 or m.kind not in ("sale", "procedure", "writeoff"):
        return None
    m.expiry_date = expiry
    db.commit()
    return m


def set_batches(db: Session, product_id: int, wh: str, targets: list[tuple], note: str | None = None) -> dict:
    """Ручний розподіл залишку складу за термінами: targets = [(термін, к-сть)], сума ≤ залишку складу.
    Решта — «без терміну». Загальний залишок не змінюється: створюються пари рухів «Терміни» між партіями."""
    cur = {e: q for (p, w, e), q in batch_balances(db, product_id, wh).items() if abs(q) > 1e-9}
    total = round(sum(cur.values()), 4)
    want: dict = defaultdict(float)
    for e, q in targets:
        if q and q > 0:
            want[e] += q
    if round(sum(want.values()), 4) > total + 1e-6:
        raise StockError(f"Сума за термінами ({sum(want.values()):g}) більша за залишок складу ({total:g})")
    rest = round(total - sum(v for e, v in want.items() if e is not None), 4)
    want[None] = rest if None not in want else want[None] + (rest - want[None])
    now = datetime.now()
    changed = 0
    for e in set(cur) | set(want):
        diff = round(want.get(e, 0.0) - cur.get(e, 0.0), 4)
        if abs(diff) > 1e-9:
            db.add(StockMove(product_id=product_id, warehouse=wh, qty=diff, kind="batch", at=now, expiry_date=e,
                             note=(note or "розподіл за термінами вручну")[:300]))
            changed += 1
    db.commit()
    return {"total": total, "changed": changed}
