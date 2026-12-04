from app.models import SessionLocal
from app.services import alerts, health_watch as hw, tg_business as tb


def test_watch_alerts_once_and_recovers(monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "send", lambda t: sent.append(t) or 1)
    state = {"ok": False}
    monkeypatch.setattr(tb, "refresh", lambda db, http=None: (state["ok"], "бота вимкнено" if not state["ok"] else "Підключено"))
    with SessionLocal() as db:
        tb.save_cfg(db, {"connection_id": "c1"})
        r = hw.run(db)
        assert any(x["key"] == "tg_business" and not x["ok"] for x in r)
        hw.run(db)
        n_fail = len([s for s in sent if "Telegram акаунта клініки" in s and "помилка" in s])
        assert n_fail == 1                                   # повторно тим самим не спамить
        state["ok"] = True
        hw.run(db)
        assert any("Telegram акаунта клініки" in s and "відновлено" in s for s in sent)
        assert hw.last(db)["rows"]
        tb.save_cfg(db, {})
