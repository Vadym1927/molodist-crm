"""Журнал збоїв: необроблені помилки сторінок (500) — щоб власник бачив, що й де впало, без доступу до сервера.
Зберігається останні 150 у SyncState `error_log`; у Telegram власнику — один раз на годину на ту саму помилку (без даних пацієнтів)."""
from __future__ import annotations

import json
import logging
import threading
import time
import traceback
from datetime import datetime

from ..models import SessionLocal, SyncState

log = logging.getLogger("errlog")
KEY, KEEP = "error_log", 150
_sent: dict[str, float] = {}
_lock = threading.Lock()         # записи йдуть з окремих потоків — по одному, щоб не губити рядки й не дублювати Telegram


def _frames(exc: BaseException) -> list[str]:
    out = []
    for fr in traceback.extract_tb(exc.__traceback__):
        fn = fr.filename.replace("\\", "/")
        if "/app/" in fn and "/site-packages/" not in fn:
            out.append(f"{fn.split('/app/', 1)[1]}:{fr.lineno} {fr.name}")
    return out[-6:]


def record(path: str, method: str, user_name: str | None, exc: BaseException) -> dict:
    if type(exc).__name__ == "CancelledError":      # завдання перервав перезапуск сервера (оновлення) — це не збій
        return {}
    with _lock:
        return _record(path, method, user_name, exc)


def _record(path: str, method: str, user_name: str | None, exc: BaseException) -> dict:
    row = {"at": datetime.now().strftime("%d.%m.%Y %H:%M:%S"), "path": path[:200], "method": method, "user": user_name or "",
           "type": type(exc).__name__, "msg": str(exc)[:300], "where": _frames(exc)}
    try:
        with SessionLocal() as db:
            st = db.get(SyncState, KEY)
            rows = json.loads(st.value) if st and st.value else []
            rows.insert(0, row)
            val = json.dumps(rows[:KEEP], ensure_ascii=False)
            if st:
                st.value, st.updated_at = val, datetime.utcnow()
            else:
                db.add(SyncState(key=KEY, value=val))
            db.commit()
    except Exception as e:      # noqa: BLE001 — журнал не повинен ламати відповідь
        log.warning("errlog save failed: %s", e)
    sig = f"{row['type']}|{path.split('?')[0]}|{(row['where'] or [''])[-1]}"
    if time.time() - _sent.get(sig, 0) > 3600:
        _sent[sig] = time.time()
        try:
            from . import alerts
            alerts.send(f"⚠️ <b>Збій у CRM</b>\n{method} {path.split('?')[0][:120]}\n{row['type']}"
                        + (f"\n{row['where'][-1]}" if row["where"] else "") + (f"\nКористувач: {user_name}" if user_name else "")
                        + "\nДеталі: Дані → Журнал збоїв")
        except Exception as e:  # noqa: BLE001
            log.warning("errlog alert failed: %s", e)
    return row


def recent(db) -> list[dict]:
    st = db.get(SyncState, KEY)
    try:
        return json.loads(st.value) if st and st.value else []
    except ValueError:
        return []


def clear(db) -> None:
    st = db.get(SyncState, KEY)
    if st:
        st.value = "[]"
        db.commit()
