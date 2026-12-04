"""Сторож інтеграцій: щогодини перевіряє зовнішні звʼязки CRM і пише власнику в Telegram, якщо щось відпало (і коли відновилось).

Що перевіряється: бот CRM і підключення акаунта клініки (Telegram Business), увімкнені канали (бот пацієнтів, Meta, TurboSMS),
свіжість резервної копії. Стан — SyncState `health_watch` (видно в «Дані → Журнал збоїв»). Сповіщення без спаму — через alerts
(те саме повідомлення не частіше ніж раз на ALERT_REPEAT_HOURS; коли полагодили — «✅ відновлено»).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import SyncState
from . import alerts

KEY = "health_watch"


def checks(db: Session, http=None) -> list[dict]:
    from . import channels as chs, tg_business as tb
    out: list[dict] = []

    def add(key: str, title: str, ok: bool, msg: str) -> None:
        out.append({"key": key, "title": title, "ok": bool(ok), "msg": str(msg)[:300]})

    if tb.cfg(db).get("connection_id"):
        try:
            ok, msg = tb.refresh(db, http)
        except Exception as e:      # noqa: BLE001
            ok, msg = False, str(e)
        add("tg_business", "Telegram акаунта клініки ↔ CRM", ok, msg)
    for ch in chs.channels(db):
        if not ch.get("on") or ch.get("type") not in ("telegram", "meta", "sms"):
            continue                 # viber_bot не чіпаємо: його перевірка перевстановлює вебхук
        try:
            ok, msg = chs.test(db, ch["id"], http)
        except Exception as e:      # noqa: BLE001
            ok, msg = False, str(e)
        add(f"ch{ch['id']}", f"Канал «{ch.get('name') or ch['type']}» ({ch['type']})", ok, msg)
    try:
        from . import backups
        bl = backups.list_backups()
        newest = bl[0]["created"] if bl else None
        if newest:
            age = datetime.now() - newest
            add("backup", "Резервна копія", age < timedelta(hours=30), f"остання {int(age.total_seconds() // 3600)} год тому")
        elif not bl:
            add("backup", "Резервна копія", False, "копій не знайдено")
    except Exception:           # noqa: BLE001
        pass
    return out


def run(db: Session, http=None, notify: bool = True) -> list[dict]:
    res = checks(db, http)
    db.merge(SyncState(key=KEY, value=json.dumps({"at": datetime.now().isoformat(timespec="minutes"), "rows": res}, ensure_ascii=False),
                       updated_at=datetime.utcnow()))
    db.commit()
    if notify:
        for r in res:
            kind = f"watch_{r['key']}"
            alerts.TITLES.setdefault(kind, r["title"])
            try:
                (alerts.success(kind, r["msg"]) if r["ok"] else alerts.failure(kind, r["msg"]))
            except Exception:       # noqa: BLE001
                pass
    return res


def last(db: Session) -> dict:
    st = db.get(SyncState, KEY)
    try:
        return json.loads(st.value) if st and st.value else {}
    except ValueError:
        return {}
