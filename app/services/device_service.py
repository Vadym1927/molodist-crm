"""Техобслуговування апаратів і контакти сервісів (/equipment/service).

Апарат → сервісна компанія, контакт, інтервал ТО, останнє й наступне ТО, гарантія; журнал робіт (ТО / ремонт / повірка) з вартістю.
Нагадування власнику в Telegram: за 14 днів до планового ТО й коли воно прострочене (не частіше ніж раз на 7 днів на апарат).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AmortAsset, ServiceDevice, DeviceServiceLog as ServiceLog, SyncState

KINDS = {"to": "Планове ТО", "repair": "Ремонт", "check": "Повірка / діагностика", "other": "Інше"}
WARN_DAYS = 14


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    import calendar
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def next_due(x: ServiceDevice) -> date | None:
    if x.next_date:
        return x.next_date
    if x.last_date and x.interval_months:
        return _add_months(x.last_date, int(x.interval_months))
    return None


def state(x: ServiceDevice, today: date | None = None) -> dict:
    today = today or date.today()
    nd = next_due(x)
    if not nd:
        return {"k": "none", "t": "графік не задано", "days": None, "next": None}
    days = (nd - today).days
    if days < 0:
        return {"k": "over", "t": f"прострочено на {-days} дн.", "days": days, "next": nd}
    if days <= WARN_DAYS:
        return {"k": "soon", "t": f"через {days} дн." if days else "сьогодні", "days": days, "next": nd}
    return {"k": "ok", "t": f"через {days} дн.", "days": days, "next": nd}


def overview(db: Session, today: date | None = None) -> list[dict]:
    today = today or date.today()
    logs: dict[int, list[ServiceLog]] = {}
    for l in db.scalars(select(ServiceLog).order_by(ServiceLog.day.desc(), ServiceLog.id.desc())):
        logs.setdefault(l.device_id, []).append(l)
    out = []
    for x in db.scalars(select(ServiceDevice).where(ServiceDevice.active.is_(True)).order_by(ServiceDevice.name)):
        ll = logs.get(x.id, [])
        out.append({"x": x, "st": state(x, today), "logs": ll, "spent": round(sum(float(l.cost or 0) for l in ll), 2),
                    "warranty": (x.warranty_until - today).days if x.warranty_until else None})
    order = {"over": 0, "soon": 1, "none": 2, "ok": 3}
    out.sort(key=lambda r: (order[r["st"]["k"]], r["st"]["days"] if r["st"]["days"] is not None else 0))
    return out


def import_assets(db: Session) -> int:
    """Додати апарати з «Амортизації», яких ще немає в списку."""
    have = {x.asset_id for x in db.scalars(select(ServiceDevice)) if x.asset_id}
    n = 0
    for a in db.scalars(select(AmortAsset).where(AmortAsset.kind == "device", AmortAsset.active.is_(True))):
        if a.id not in have:
            db.add(ServiceDevice(name=a.name, asset_id=a.id))
            n += 1
    db.commit()
    return n


def add_log(db: Session, x: ServiceDevice, day: date, kind: str, what: str, cost: float | None, by: str, user_id: int | None) -> ServiceLog:
    l = ServiceLog(device_id=x.id, day=day, kind=kind if kind in KINDS else "other", what=(what or "").strip()[:2000] or None,
                   cost=cost, by=(by or "").strip()[:200] or None, user_id=user_id)
    db.add(l)
    if l.kind == "to" and (not x.last_date or day >= x.last_date):
        x.last_date, x.next_date = day, None                # наступне ТО знову рахується від дати + інтервал
    db.commit()
    return l


def due_alerts(db: Session, today: date | None = None) -> list[str]:
    """Тексти нагадувань власнику (і позначка, щоб не повторювати частіше ніж раз на 7 днів)."""
    today = today or date.today()
    st = db.get(SyncState, "device_service_alerts")
    try:
        sent = json.loads(st.value) if st and st.value else {}
    except ValueError:
        sent = {}
    out = []
    for r in overview(db, today):
        x, s = r["x"], r["st"]
        if s["k"] not in ("over", "soon"):
            continue
        last = sent.get(str(x.id))
        if last and (today - date.fromisoformat(last)).days < 7:
            continue
        who = " · ".join(v for v in (x.vendor, x.contact, x.phone) if v)
        out.append(f"🛠 <b>{x.name}</b>: планове ТО {s['next']:%d.%m.%Y} — {s['t']}" + (f"\nСервіс: {who}" if who else ""))
        sent[str(x.id)] = today.isoformat()
    if out:
        db.merge(SyncState(key="device_service_alerts", value=json.dumps(sent), updated_at=datetime.utcnow()))
        db.commit()
    return out
