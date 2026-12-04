"""Цінники: коли змінилась ціна продажу товару, що стоїть на вітрині, — адміністраторам задача «перебити цінник» і Telegram.

У ПРРО ціна оновлюється сама, тож ідеться лише про паперовий цінник / стікер на полиці.
Щогодини порівнюємо поточну ціну з запамʼятаною (SyncState `price_tags`); перший запуск лише запамʼятовує, без сповіщень.
Ловить зміну будь-яким шляхом: планування цін, картка товару, прайс постачальника, імпорт.
"""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Product, SyncState, Task

KEY = "price_tags"
WAREHOUSE = "vitrina"


def _fmt(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").replace(".00", "").replace(".", ",")


def check(db: Session, notify: bool = True) -> list[dict]:
    from . import stock
    st = db.get(SyncState, KEY)
    try:
        known = json.loads(st.value) if st and st.value else None
    except ValueError:
        known = None
    on_shelf = {pid for (pid, wh), q in stock.balances(db, WAREHOUSE).items() if q > 1e-9}
    cur: dict[str, float] = {}
    changes: list[dict] = []
    for p in db.scalars(select(Product).where(Product.id.in_(on_shelf))) if on_shelf else []:
        if not p.price:
            continue
        cur[str(p.id)] = float(p.price)
        old = (known or {}).get(str(p.id))
        if known is not None and old is not None and abs(float(old) - float(p.price)) > 0.005:
            changes.append({"id": p.id, "name": p.name, "sku": p.sku, "old": float(old), "new": float(p.price)})
    merged = dict(known or {})
    merged.update(cur)                                   # товари, яких зараз немає на вітрині, памʼятаємо зі старою ціною
    db.merge(SyncState(key=KEY, value=json.dumps(merged), updated_at=datetime.utcnow()))
    for c in changes:
        key = f"pricetag:{c['id']}:{c['new']:.2f}"
        if not db.scalar(select(Task).where(Task.source_key == key)):
            db.add(Task(title=f"Перебити цінник: {c['name']}"[:300], kind="stock", priority="normal", assignee_role="admin",
                        source_key=key, due_date=date.today(),
                        description=f"Ціна змінилась: було {_fmt(c['old'])} ₴ → стало {_fmt(c['new'])} ₴."
                                    + (f" Артикул {c['sku']}." if c.get("sku") else "") + " У ПРРО ціна вже нова — замініть цінник на вітрині."))
    db.commit()
    if changes and notify:
        try:
            from . import tg_notify
            from html import escape
            lines = [f"• {escape(c['name'])}: {_fmt(c['old'])} → <b>{_fmt(c['new'])} ₴</b>" for c in changes[:30]]
            text = ("🏷 <b>Перебити цінники на вітрині</b>\n" + "\n".join(lines)
                    + (f"\n… і ще {len(changes) - 30}" if len(changes) > 30 else "") + "\n\nУ ПРРО ціна вже нова. Задачі — у CRM → Задачі.")
            for u in tg_notify.recipients(db, "admin"):
                tg_notify.send_text(u.telegram_chat_id, text)
        except Exception:       # noqa: BLE001
            pass
    return changes
