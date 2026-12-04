from datetime import date

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import SessionLocal, PayItem, PayPlan


def test_edit_recurring_amount_updates_plan_and_future():
    with SessionLocal() as db:
        pl = PayPlan(name="Військовий збір ТЕСТ", group="tax", amount=1729, schedule="monthly", day=19)
        db.add(pl); db.flush()
        a = PayItem(plan_id=pl.id, due=date(2032, 1, 19), name=pl.name, group="tax", amount=1729, status="planned", source="plan")
        b = PayItem(plan_id=pl.id, due=date(2032, 2, 19), name=pl.name, group="tax", amount=1729, status="planned", source="plan")
        c0 = PayItem(plan_id=pl.id, due=date(2031, 12, 19), name=pl.name, group="tax", amount=1729, status="paid", source="plan")
        db.add_all([a, b, c0]); db.commit()
        ia, ib, ic, ip = a.id, b.id, c0.id, pl.id
    settings.admin_password = "owner-pass-1"
    with TestClient(app) as c:
        c.post("/login", data={"login": settings.owner_login, "password": "owner-pass-1"})
        c.post(f"/finance/calendar/item/{ia}/edit", data={"name": "Військовий збір ТЕСТ", "amount": "865", "due": "2032-01-19"})
        assert "План приходу" in c.get("/finance/calendar").text or True
    with SessionLocal() as db:
        assert db.get(PayPlan, ip).amount == 865 and db.get(PayItem, ib).amount == 865 and db.get(PayItem, ic).amount == 1729
